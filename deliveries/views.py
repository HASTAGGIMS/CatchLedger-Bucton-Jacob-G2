from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required

from .forms import DeliveryForm, DeliveryItemFormSet, VoidDeliveryForm
from .models import AuditLog, Delivery, PriceRate


@login_required
def delivery_list(request):
    """BR-05/06 via Section 2.2: Recorder, Cashier, Manager can all view deliveries."""
    deliveries = (
        Delivery.objects.select_related("fisher", "boat", "recorded_by")
        .prefetch_related("items")
        .annotate(fisher_full_name=Concat("fisher__first_name", Value(" "), "fisher__last_name"))
    )

    fisher_q = request.GET.get("fisher", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    if fisher_q:
        # ISS-04 fix: match first name, last name, OR the full "First Last" name,
        # so searching "Ramon Dela Cruz" works, not just "Ramon" or "Dela Cruz" alone.
        deliveries = deliveries.filter(
            Q(fisher__first_name__icontains=fisher_q)
            | Q(fisher__last_name__icontains=fisher_q)
            | Q(fisher_full_name__icontains=fisher_q)
        )
    if date_from:
        deliveries = deliveries.filter(landed_at__date__gte=date_from)
    if date_to:
        deliveries = deliveries.filter(landed_at__date__lte=date_to)

    return render(
        request,
        "deliveries/delivery_list.html",
        {
            "deliveries": deliveries,
            "fisher_q": fisher_q,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


@role_required("Recorder", "Manager")
def delivery_create(request):
    """BR-06: only a Recorder or a Manager may create deliveries."""
    if request.method == "POST":
        form = DeliveryForm(request.POST)
        formset = DeliveryItemFormSet(request.POST, instance=Delivery())
        if form.is_valid() and formset.is_valid():
            landed_at = form.cleaned_data["landed_at"]
            price_errors = []
            items_data = []
            for item_form in formset.forms:
                if not item_form.cleaned_data or item_form.cleaned_data.get("DELETE"):
                    continue
                species = item_form.cleaned_data["species"]
                grade = item_form.cleaned_data["grade"]
                rate = PriceRate.rate_for(species, grade, landed_at.date())
                if rate is None:  # BR-15
                    item_form.add_error(
                        None,
                        f"No price rate found for {species} grade {grade} on or before {landed_at.date()}.",
                    )
                    price_errors.append(True)
                else:
                    items_data.append((item_form, rate))

            if not price_errors:
                with transaction.atomic():
                    delivery = form.save(commit=False)
                    delivery.recorded_by = request.user
                    delivery.save()
                    for item_form, rate in items_data:
                        item = item_form.save(commit=False)
                        item.delivery = delivery
                        item.price_per_kg = rate.price_per_kg
                        item.save()
                    AuditLog.objects.create(
                        user=request.user,
                        table_name=AuditLog.Table.DELIVERY,
                        record_id=delivery.pk,
                        action=AuditLog.Action.CREATE,
                    )
                messages.success(request, f"Delivery {delivery.delivery_no} recorded.")
                return redirect("deliveries:delivery_detail", pk=delivery.pk)
            else:
                messages.error(request, "The delivery was not saved. Please correct the errors below.")
        else:
            messages.error(request, "The delivery was not saved. Please correct the errors below.")
    else:
        form = DeliveryForm()
        formset = DeliveryItemFormSet(instance=Delivery())

    return render(request, "deliveries/delivery_form.html", {"form": form, "formset": formset, "mode": "create"})


@login_required
def delivery_detail(request, pk):
    delivery = get_object_or_404(
        Delivery.objects.select_related("fisher", "boat", "recorded_by").prefetch_related("items__species"), pk=pk
    )
    can_edit = delivery.editable_by(request.user)
    can_void = request.user.is_manager and delivery.status != Delivery.Status.VOIDED
    return render(
        request,
        "deliveries/delivery_detail.html",
        {"delivery": delivery, "can_edit": can_edit, "can_void": can_void},
    )


AUDITED_DELIVERY_FIELDS = ["fisher_id", "boat_id", "landed_at", "remarks"]


@login_required
def delivery_edit(request, pk):
    delivery = get_object_or_404(Delivery, pk=pk)
    if not delivery.editable_by(request.user):  # BR-07
        raise PermissionDenied(
            "This delivery can no longer be edited. Recorders may only edit deliveries on the day they "
            "were recorded; later corrections require a Manager."
        )

    # Captured before binding the form: Django's ModelForm.is_valid() mutates
    # `instance` in place during validation (_post_clean -> construct_instance),
    # so reading "before" values after is_valid() would already show the new
    # ones. This must happen first.
    before = {field: getattr(delivery, field) for field in AUDITED_DELIVERY_FIELDS}
    before_item_count = delivery.items.count()

    if request.method == "POST":
        form = DeliveryForm(request.POST, instance=delivery)
        formset = DeliveryItemFormSet(request.POST, instance=delivery)
        if form.is_valid() and formset.is_valid():
            landed_at = form.cleaned_data["landed_at"]
            price_errors = []
            items_data = []
            for item_form in formset.forms:
                if not item_form.cleaned_data or item_form.cleaned_data.get("DELETE"):
                    continue
                species = item_form.cleaned_data["species"]
                grade = item_form.cleaned_data["grade"]
                instance = item_form.instance
                is_new = instance.pk is None
                species_or_grade_changed = (not is_new) and (
                    instance.species_id != species.id or instance.grade != grade
                )
                if is_new or species_or_grade_changed:
                    # ISS-01 fix: only look up a (possibly different, possibly newer)
                    # price when the line is new or its species/grade changed.
                    rate = PriceRate.rate_for(species, grade, landed_at.date())
                    if rate is None:
                        item_form.add_error(
                            None,
                            f"No price rate found for {species} grade {grade} on or before {landed_at.date()}.",
                        )
                        price_errors.append(True)
                    else:
                        items_data.append((item_form, rate.price_per_kg))
                else:
                    # Unchanged species/grade: keep the price recorded at the time of
                    # delivery (BR-16). A later price-rate change must never alter it.
                    items_data.append((item_form, instance.price_per_kg))

            if not price_errors:
                with transaction.atomic():
                    delivery = form.save()
                    for item_form, price_per_kg in items_data:
                        item = item_form.save(commit=False)
                        item.delivery = delivery
                        item.price_per_kg = price_per_kg
                        item.save()
                    formset.save_existing_objects()
                    for obj in formset.deleted_objects:
                        obj.delete()

                    # ISS-06 fix: record which fields actually changed, with their
                    # old and new values, instead of one vague "edited" entry.
                    changed_any = False
                    for field in AUDITED_DELIVERY_FIELDS:
                        after_value = getattr(delivery, field)
                        if before[field] != after_value:
                            changed_any = True
                            AuditLog.objects.create(
                                user=request.user,
                                table_name=AuditLog.Table.DELIVERY,
                                record_id=delivery.pk,
                                action=AuditLog.Action.UPDATE,
                                field_name=field,
                                old_value=str(before[field]),
                                new_value=str(after_value),
                                reason="Edited via delivery edit form",
                            )
                    after_item_count = delivery.items.count()
                    if after_item_count != before_item_count:
                        changed_any = True
                        AuditLog.objects.create(
                            user=request.user,
                            table_name=AuditLog.Table.DELIVERY,
                            record_id=delivery.pk,
                            action=AuditLog.Action.UPDATE,
                            field_name="items",
                            old_value=str(before_item_count),
                            new_value=str(after_item_count),
                            reason="Edited via delivery edit form",
                        )
                    if not changed_any:
                        AuditLog.objects.create(
                            user=request.user,
                            table_name=AuditLog.Table.DELIVERY,
                            record_id=delivery.pk,
                            action=AuditLog.Action.UPDATE,
                            reason="Edited via delivery edit form (no field changes detected)",
                        )
                messages.success(request, f"Delivery {delivery.delivery_no} updated.")
                return redirect("deliveries:delivery_detail", pk=delivery.pk)
            else:
                messages.error(request, "The delivery was not saved. Please correct the errors below.")
        else:
            messages.error(request, "The delivery was not saved. Please correct the errors below.")
    else:
        form = DeliveryForm(instance=delivery)
        formset = DeliveryItemFormSet(instance=delivery)

    return render(
        request,
        "deliveries/delivery_form.html",
        {"form": form, "formset": formset, "mode": "edit", "delivery": delivery},
    )


@role_required("Manager")
def delivery_void(request, pk):
    """BR-25: deliveries are never deleted, only voided, with a reason. Manager only."""
    delivery = get_object_or_404(Delivery, pk=pk)
    if delivery.status == Delivery.Status.VOIDED:
        messages.info(request, "This delivery is already voided.")
        return redirect("deliveries:delivery_detail", pk=delivery.pk)

    if request.method == "POST":
        form = VoidDeliveryForm(request.POST)
        if form.is_valid():
            reason = form.cleaned_data["reason"]
            with transaction.atomic():
                delivery.status = Delivery.Status.VOIDED
                delivery.void_reason = reason
                delivery.save()
                AuditLog.objects.create(
                    user=request.user,
                    table_name=AuditLog.Table.DELIVERY,
                    record_id=delivery.pk,
                    action=AuditLog.Action.VOID,
                    reason=reason,
                )
            messages.success(request, f"Delivery {delivery.delivery_no} voided.")
            return redirect("deliveries:delivery_detail", pk=delivery.pk)
    else:
        form = VoidDeliveryForm()

    return render(request, "deliveries/delivery_void.html", {"delivery": delivery, "form": form})
