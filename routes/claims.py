import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

import cloudinary.uploader
from cryptography.fernet import InvalidToken
from flask import (
    abort,
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import Claim, Item
from utils.decorators import admin_required
from utils.handover import (
    decrypt_handover_code,
    generate_handover_code,
    verify_handover_code,
)

claims_bp = Blueprint("claims", __name__)
HANDOVER_CODE_TTL = timedelta(hours=48)
HANDOVER_MAX_ATTEMPTS = 5


def _utcnow():
    return datetime.now(timezone.utc)


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _handover_code_is_active(claim, now=None):
    now = now or _utcnow()
    return (
        claim.status == "approved"
        and claim.handover_code_hash is not None
        and claim.handover_code_encrypted is not None
        and claim.handover_code_used_at is None
        and claim.handover_code_expires_at is not None
        and _as_utc(claim.handover_code_expires_at) > now
        and claim.handover_attempt_count < HANDOVER_MAX_ATTEMPTS
        and claim.item.resolution_status == "active"
    )


def _handover_code_state(claim, now=None):
    now = now or _utcnow()
    if claim.handover_code_used_at is not None:
        return "redeemed"
    if (
        claim.handover_code_hash
        and claim.handover_code_expires_at
        and _as_utc(claim.handover_code_expires_at) <= now
    ):
        return "expired"
    if (
        claim.handover_code_hash
        and claim.handover_code_expires_at
        and claim.handover_attempt_count >= HANDOVER_MAX_ATTEMPTS
        and _as_utc(claim.handover_code_expires_at) > now
    ):
        return "locked"
    if _handover_code_is_active(claim, now):
        return "active"
    if claim.handover_code_hash:
        return "inactive"
    return "not_issued"


def _issue_handover_code(claim):
    for _ in range(100):
        _, code_hash, encrypted_code = generate_handover_code(claim.claim_id)
        if not Claim.query.filter_by(handover_code_hash=code_hash).first():
            claim.handover_code_hash = code_hash
            claim.handover_code_encrypted = encrypted_code
            claim.handover_code_expires_at = _utcnow() + HANDOVER_CODE_TTL
            claim.handover_code_used_at = None
            claim.handover_completed_at = None
            claim.handover_attempt_count = 0
            return
    raise RuntimeError("Could not generate an unused handover code.")


def _handover_csrf_token():
    token = session.get("_handover_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_handover_csrf_token"] = token
    return token


def _valid_handover_csrf_token():
    expected_token = session.get("_handover_csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    return bool(
        expected_token
        and hmac.compare_digest(expected_token, submitted_token)
    )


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

        item = (
            Item.query
            .filter_by(item_id=item_id)
            .with_for_update()
            .first_or_404()
        )
        if (
            not item.status
            or item.status.strip().casefold() != "found"
            or item.report_status != "approved"
            or item.resolution_status != "active"
            or item.reporter_id == current_user.user_id
        ):
            flash("This item is not currently available for claiming.", "error")
            return redirect(url_for("items.browse"))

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
    handover_codes = {}
    for claim in claims:
        if not _handover_code_is_active(claim):
            continue
        try:
            handover_codes[claim.claim_id] = decrypt_handover_code(
                claim.claim_id,
                claim.handover_code_encrypted
            )
        except (InvalidToken, UnicodeDecodeError, ValueError):
            current_app.logger.exception(
                "Could not decrypt active handover code for claim %s.",
                claim.claim_id
            )
            flash(
                "A handover code could not be displayed. Please contact an administrator.",
                "error"
            )
    return render_template(
        "my_claims.html",
        claims=claims,
        handover_codes=handover_codes,
        handover_code_states={
            claim.claim_id: _handover_code_state(claim)
            for claim in claims
        }
    )


@claims_bp.route("/my-handover")
@login_required
def finder_handover():
    claims = (
        Claim.query
        .join(Item)
        .filter(
            Item.reporter_id == current_user.user_id,
            Item.report_status == "approved",
            Item.resolution_status == "active",
            Claim.status == "approved"
        )
        .order_by(Claim.created_at.desc())
        .all()
    )
    return render_template(
        "handover.html",
        claims=claims,
        handover_csrf_token=_handover_csrf_token(),
        handover_code_states={
            claim.claim_id: _handover_code_state(claim)
            for claim in claims
        }
    )


@claims_bp.route(
    "/handover/<int:claim_id>/verify",
    methods=["POST"]
)
@login_required
def verify_handover(claim_id):
    if not _valid_handover_csrf_token():
        flash("The handover could not be verified.", "error")
        return redirect(url_for("claims.finder_handover"))

    owned_claim = (
        Claim.query
        .join(Item)
        .filter(
            Claim.claim_id == claim_id,
            Item.reporter_id == current_user.user_id
        )
        .first()
    )
    if owned_claim is None:
        flash("The handover could not be verified.", "error")
        return redirect(url_for("claims.finder_handover"))

    item = (
        Item.query
        .filter_by(item_id=owned_claim.item_id)
        .with_for_update()
        .first()
    )
    claim = (
        Claim.query
        .filter_by(claim_id=claim_id, item_id=owned_claim.item_id)
        .with_for_update()
        .first()
    )
    if item is None or claim is None:
        flash("The handover could not be verified.", "error")
        return redirect(url_for("claims.finder_handover"))

    code = request.form.get("handover_code", "").strip()
    code_is_valid = bool(
        re.fullmatch(r"[0-9]{6}", code)
        and claim.handover_code_hash
        and verify_handover_code(
            code,
            claim.handover_code_hash
        )
    )
    if (
        not _handover_code_is_active(claim)
        or item.reporter_id != current_user.user_id
        or item.report_status != "approved"
        or not item.status
        or item.status.strip().casefold() != "found"
        or claim.handover_attempt_count >= HANDOVER_MAX_ATTEMPTS
        or not code_is_valid
    ):
        if (
            _handover_code_is_active(claim)
            and claim.handover_attempt_count < HANDOVER_MAX_ATTEMPTS
            and not code_is_valid
        ):
            claim.handover_attempt_count += 1
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.exception(
                    "Could not record a handover verification attempt."
                )
                flash("The handover could not be verified.", "error")
                return redirect(url_for("claims.finder_handover"))
        else:
            db.session.rollback()
        flash("The handover could not be verified.", "error")
        return redirect(url_for("claims.finder_handover"))

    try:
        now = _utcnow()
        claim.status = "completed"
        claim.handover_code_used_at = now
        claim.handover_completed_at = now
        claim.handover_code_encrypted = None
        item.resolution_status = "resolved"

        other_claims = (
            Claim.query
            .filter(
                Claim.item_id == item.item_id,
                Claim.claim_id != claim.claim_id,
                Claim.status.in_(["pending", "more_info", "approved"])
            )
            .with_for_update()
            .all()
        )
        for other_claim in other_claims:
            other_claim.status = "rejected"
            other_claim.admin_notes = (
                "This item has already been handed over to another claimant."
            )
            other_claim.handover_code_hash = None
            other_claim.handover_code_encrypted = None
            other_claim.handover_code_expires_at = None

        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Could not complete handover for claim %s.",
            claim_id
        )
        flash("The handover could not be verified. Please try again.", "error")
        return redirect(url_for("claims.finder_handover"))

    flash("Handover confirmed. The item is now marked as resolved.", "success")
    return redirect(url_for("claims.finder_handover"))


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
    claims = (
        Claim.query
        .filter_by(status="pending")
        .order_by(Claim.created_at.desc())
        .all()
    )
    return render_template(
        "admin/claims.html",
        claims=claims,
        handover_csrf_token=_handover_csrf_token(),
        handover_code_states={
            claim.claim_id: _handover_code_state(claim)
            for claim in claims
        }
    )


@claims_bp.route("/admin/claims/<int:claim_id>/review", methods=["POST"])
@admin_required
def review_claim(claim_id):
    if not _valid_handover_csrf_token():
        flash("The claim review could not be verified.", "error")
        return redirect(url_for("claims.admin_claims"))

    claim = Claim.query.get_or_404(claim_id)
    action = request.form.get("action")
    admin_notes = request.form.get("admin_notes", "").strip()

    if claim.status not in ["pending", "more_info"]:
        flash("This claim can no longer be reviewed.", "error")
        return redirect(url_for("claims.admin_claims"))

    if action == "approve":
        item = (
            Item.query
            .filter_by(item_id=claim.item_id)
            .with_for_update()
            .first()
        )
        claim = (
            Claim.query
            .filter_by(claim_id=claim_id)
            .with_for_update()
            .first_or_404()
        )
        if claim.status not in ["pending", "more_info"]:
            flash("This claim can no longer be reviewed.", "error")
            return redirect(url_for("claims.admin_claims"))
        if (
            item is None
            or item.reporter_id is None
            or item.report_status != "approved"
            or item.resolution_status != "active"
            or not item.status
            or item.status.strip().casefold() != "found"
        ):
            flash(
                "This claim cannot be approved because its item is unavailable.",
                "error"
            )
            return redirect(url_for("claims.admin_claims"))

        another_approved_claim = Claim.query.filter(
            Claim.item_id == item.item_id,
            Claim.claim_id != claim.claim_id,
            Claim.status == "approved"
        ).first()
        if another_approved_claim:
            flash(
                "Another claim for this item is already approved.",
                "error"
            )
            return redirect(url_for("claims.admin_claims"))

        claim.status = "approved"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        try:
            _issue_handover_code(claim)
        except RuntimeError:
            db.session.rollback()
            current_app.logger.error(
                "Could not generate an unused code for claim %s.",
                claim_id
            )
            flash("A handover code could not be generated.", "error")
            return redirect(url_for("claims.admin_claims"))
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception(
                "Could not generate a handover code for claim %s.",
                claim_id
            )
            flash("A handover code could not be generated.", "error")
            return redirect(url_for("claims.admin_claims"))
        success_message = (
            "Claim approved. The claimant can view the handover code in My Claims."
        )
    elif action == "reject":
        claim.status = "rejected"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        success_message = "Claim rejected."
    elif action == "more_info":
        claim.status = "more_info"
        claim.admin_notes = admin_notes
        claim.reviewed_by = current_user.user_id
        success_message = "More information requested."
    else:
        abort(400)

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Could not review claim %s.",
            claim_id
        )
        flash("The claim review could not be saved. Please try again.", "error")
        return redirect(url_for("claims.admin_claims"))

    flash(success_message, "success")
    return redirect(url_for("claims.admin_claims"))


@claims_bp.route(
    "/admin/claims/<int:claim_id>/regenerate-code",
    methods=["POST"]
)
@admin_required
def regenerate_handover_code(claim_id):
    if not _valid_handover_csrf_token():
        flash("The handover code could not be regenerated.", "error")
        return redirect(url_for("claims.admin_claims"))

    claim = Claim.query.get_or_404(claim_id)

    item = (
        Item.query
        .filter_by(item_id=claim.item_id)
        .with_for_update()
        .first()
    )
    claim = (
        Claim.query
        .filter_by(claim_id=claim_id)
        .with_for_update()
        .first_or_404()
    )
    if (
        claim.status != "approved"
        or item is None
        or item.reporter_id is None
        or item.report_status != "approved"
        or item.resolution_status != "active"
        or not item.status
        or item.status.strip().casefold() != "found"
    ):
        flash(
            "A code can only be issued for an approved claim on an active item.",
            "error"
        )
        return redirect(url_for("claims.admin_claims"))

    another_approved_claim = Claim.query.filter(
        Claim.item_id == item.item_id,
        Claim.claim_id != claim.claim_id,
        Claim.status == "approved"
    ).first()
    if another_approved_claim:
        flash("Another claim for this item is already approved.", "error")
        return redirect(url_for("claims.admin_claims"))

    try:
        _issue_handover_code(claim)
    except RuntimeError:
        db.session.rollback()
        current_app.logger.error(
            "Could not generate an unused code for claim %s.",
            claim_id
        )
        flash("A handover code could not be regenerated.", "error")
        return redirect(url_for("claims.admin_claims"))
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Could not regenerate handover code for claim %s.",
            claim_id
        )
        flash("The handover code could not be regenerated.", "error")
        return redirect(url_for("claims.admin_claims"))
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Could not regenerate handover code for claim %s.",
            claim_id
        )
        flash("The handover code could not be regenerated.", "error")
        return redirect(url_for("claims.admin_claims"))

    flash("A new code is available to the claimant in My Claims.", "success")
    return redirect(url_for("claims.admin_claims"))
