from datetime import datetime

import cloudinary.uploader
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
    abort,
)
from flask_login import current_user, login_required

from extensions import db
from models import Claim, Item
from utils.decorators import admin_required

claims_bp = Blueprint("claims", __name__)


@claims_bp.route("/claim/<int:item_id>", methods=["GET", "POST"])
@login_required
def claim_item(item_id):
    item = Item.query.get_or_404(item_id)

    if (
        not item.status
        or item.status.strip().casefold() != "found"
        or item.report_status != "approved"
        or item.resolution_status != "active"
    ):
        flash("This item is not currently available for claiming.", "error")
        return redirect(url_for("items.browse"))

    if item.reporter_id == current_user.user_id:
        flash("You cannot claim an item that you reported yourself.", "error")
        return redirect(url_for("items.browse"))

    if request.method == "POST":
        contact_phone = request.form.get("contact_phone", "").strip()
        lost_date_value = request.form.get("lost_date", "")
        lost_location = request.form.get("lost_location", "").strip()
        item_description = request.form.get("item_description", "").strip()
        unique_identifiers = request.form.get("unique_identifiers", "").strip()
        additional_info = request.form.get("additional_info", "").strip()

        if not all([
            contact_phone,
            lost_date_value,
            lost_location,
            item_description,
            unique_identifiers
        ]):
            flash("Please fill in all required claim fields.", "error")
            return redirect(url_for("claims.claim_item", item_id=item_id))

        try:
            lost_date = datetime.strptime(
                lost_date_value,
                "%Y-%m-%d"
            ).date()
        except ValueError:
            flash("Please enter a valid lost date.", "error")
            return redirect(url_for("claims.claim_item", item_id=item_id))

        existing_claim = Claim.query.filter(
            Claim.item_id == item_id,
            Claim.claimant_id == current_user.user_id,
            Claim.status.in_(["pending", "more_info", "approved"])
        ).first()

        if existing_claim:
            flash("You already have an active claim for this item.", "error")
            return redirect(url_for("items.browse"))

        try:
            evidence = request.files.get("evidence_image")
            evidence_url = None
            if evidence and evidence.filename != "":
                result = cloudinary.uploader.upload(
                    evidence,
                    folder="findit/claims"
                )
                evidence_url = result["secure_url"]

            new_claim = Claim(
                item_id=item.item_id,
                claimant_id=current_user.user_id,
                contact_phone=contact_phone,
                lost_date=lost_date,
                lost_location=lost_location,
                item_description=item_description,
                unique_identifiers=unique_identifiers,
                additional_info=additional_info,
                evidence_image=evidence_url,
                status="pending"
            )
            db.session.add(new_claim)
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Claim submission failed.")
            flash("Could not submit your claim. Please try again.", "error")
            return redirect(url_for("claims.claim_item", item_id=item_id))

        flash("Your claim has been submitted for admin review.", "success")
        return redirect(url_for("items.browse"))

    return render_template("claim.html", item=item)


@claims_bp.route("/my-claims")
@login_required
def my_claims():
    claims = (
        Claim.query
        .filter_by(claimant_id=current_user.user_id)
        .order_by(Claim.created_at.desc())
        .all()
    )
    return render_template("my_claims.html", claims=claims)


@claims_bp.route(
    "/my-claims/<int:claim_id>/update",
    methods=["GET", "POST"]
)
@login_required
def update_claim(claim_id):
    claim = Claim.query.filter_by(
        claim_id=claim_id,
        claimant_id=current_user.user_id
    ).first_or_404()

    if claim.status != "more_info":
        flash("Only claims needing more information can be updated.", "error")
        return redirect(url_for("claims.my_claims"))

    if request.method == "POST":
        contact_phone = request.form.get("contact_phone", "").strip()
        lost_date_value = request.form.get("lost_date", "")
        lost_location = request.form.get("lost_location", "").strip()
        item_description = request.form.get("item_description", "").strip()
        unique_identifiers = request.form.get("unique_identifiers", "").strip()
        additional_info = request.form.get("additional_info", "").strip()

        if not all([
            contact_phone,
            lost_date_value,
            lost_location,
            item_description,
            unique_identifiers
        ]):
            flash("Please fill in all required claim fields.", "error")
            return redirect(url_for("claims.update_claim", claim_id=claim_id))

        try:
            lost_date = datetime.strptime(
                lost_date_value,
                "%Y-%m-%d"
            ).date()
        except ValueError:
            flash("Please enter a valid lost date.", "error")
            return redirect(url_for("claims.update_claim", claim_id=claim_id))

        try:
            evidence = request.files.get("evidence_image")
            if evidence and evidence.filename != "":
                result = cloudinary.uploader.upload(
                    evidence,
                    folder="findit/claims"
                )
                claim.evidence_image = result["secure_url"]

            claim.contact_phone = contact_phone
            claim.lost_date = lost_date
            claim.lost_location = lost_location
            claim.item_description = item_description
            claim.unique_identifiers = unique_identifiers
            claim.additional_info = additional_info
            claim.status = "pending"
            claim.admin_notes = None
            claim.reviewed_by = None
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Claim update failed.")
            flash("Could not update your claim. Please try again.", "error")
            return redirect(url_for("claims.update_claim", claim_id=claim_id))

        flash("Your claim was updated and resubmitted for review.", "success")
        return redirect(url_for("claims.my_claims"))

    return render_template(
        "claim.html",
        item=claim.item,
        claim=claim
    )


@claims_bp.route("/admin/claims")
@admin_required
def admin_claims():
    claims = Claim.query.order_by(Claim.created_at.desc()).all()
    return render_template("admin/claims.html", claims=claims)


@claims_bp.route("/admin/claims/<int:claim_id>/review", methods=["POST"])
@admin_required
def review_claim(claim_id):
    claim = Claim.query.get_or_404(claim_id)
    action = request.form.get("action")
    admin_notes = request.form.get("admin_notes", "").strip()

    if claim.status not in ["pending", "more_info"]:
        flash("This claim can no longer be reviewed.", "error")
        return redirect(url_for("claims.admin_claims"))

    if action == "approve":
        claim.status = "approved"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        flash("Claim approved. Arrange the handover with the parties.", "success")
    elif action == "reject":
        claim.status = "rejected"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        flash("Claim rejected.", "success")
    elif action == "more_info":
        claim.status = "more_info"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        flash("More information requested.", "success")
    else:
        abort(400)

    db.session.commit()
    return redirect(url_for("claims.admin_claims"))


@claims_bp.route(
    "/admin/claims/<int:claim_id>/complete",
    methods=["POST"]
)
@admin_required
def complete_claim(claim_id):
    claim = Claim.query.get_or_404(claim_id)

    if claim.status != "approved":
        flash("Only approved claims can be completed.", "error")
        return redirect(url_for("claims.admin_claims"))

    claim.status = "completed"
    claim.reviewed_by = current_user.user_id
    claim.item.resolution_status = "resolved"

    other_claims = Claim.query.filter(
        Claim.item_id == claim.item_id,
        Claim.claim_id != claim.claim_id,
        Claim.status.in_(["pending", "more_info", "approved"])
    ).all()

    for other_claim in other_claims:
        other_claim.status = "rejected"
        other_claim.admin_notes = (
            "This item has already been handed over to another claimant."
        )
        other_claim.reviewed_by = current_user.user_id

    db.session.commit()
    flash("Handover completed. Item marked as resolved.", "success")
    return redirect(url_for("claims.admin_claims"))
