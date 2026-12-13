from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from extensions import db
from models import Claim, Item
from utils.decorators import admin_required

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    total_items = Item.query.count()
    lost_items = Item.query.filter_by(status="Lost").count()
    found_items = Item.query.filter_by(status="Found").count()
    pending_reports = Item.query.filter_by(report_status="pending").count()
    pending_claims = Claim.query.filter_by(status="pending").count()
    recent_reports = (
        Item.query
        .order_by(Item.item_id.desc())
        .limit(5)
        .all()
    )

    return render_template(
        "admin/dashboard.html",
        total_items=total_items,
        lost_items=lost_items,
        found_items=found_items,
        pending_reports=pending_reports,
        pending_claims=pending_claims,
        recent_reports=recent_reports
    )


@admin_bp.route("/admin/manage")
@admin_required
def admin_manage():
    browseable_items = (
        Item.query
        .filter_by(report_status="approved", resolution_status="active")
        .order_by(Item.item_id.desc())
        .all()
    )
    return render_template(
        "admin/manage.html",
        all_items=browseable_items
    )


@admin_bp.route("/admin/report-requests")
@admin_required
def admin_report_requests():
    reports = (
        Item.query
        .filter_by(report_status="pending")
        .order_by(Item.item_id.desc())
        .all()
    )
    return render_template("admin/report_requests.html", reports=reports)


@admin_bp.route("/admin/review-item/<int:item_id>", methods=["POST"])
@admin_required
def review_item(item_id):
    item = Item.query.get_or_404(item_id)
    action = request.form.get("action")

    if item.report_status != "pending":
        flash("This report has already been reviewed.", "error")
        return redirect(url_for("admin.admin_report_requests"))

    if action == "approve":
        item.report_status = "approved"
        item.reviewed_by = current_user.user_id
        flash("Item report approved.", "success")
    elif action == "reject":
        item.report_status = "rejected"
        item.reviewed_by = current_user.user_id
        flash("Item report rejected.", "success")
    else:
        abort(400)

    db.session.commit()
    return redirect(url_for("admin.admin_report_requests"))
