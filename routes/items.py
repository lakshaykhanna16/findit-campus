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
)
from flask_login import current_user, login_required
from sqlalchemy import func, or_

from extensions import db
from models import Claim, Item
from utils.decorators import admin_required

items_bp = Blueprint("items", __name__)


@items_bp.route("/")
def home():
    return render_template("index.html")


@items_bp.route("/faq")
def faq():
    return render_template("faq.html")


@items_bp.route("/contact")
def contact():
    return render_template("contact.html")


@items_bp.route("/browse")
def browse():
    search_query = request.args.get("q", "").strip()
    selected_status = request.args.get("status", "all").strip().casefold()
    selected_category = request.args.get("category", "all").strip().casefold()
    selected_sort = request.args.get("sort", "new").strip().casefold()
    if selected_status not in {"all", "lost", "found"}:
        selected_status = "all"
    if selected_category not in {"all", "wallets", "pens", "books", "other"}:
        selected_category = "all"

    items_query = (
        Item.query
        .filter_by(
            report_status="approved",
            resolution_status="active"
        )
    )

    if selected_status in {"lost", "found"}:
        items_query = items_query.filter(
            func.lower(func.trim(Item.status)) == selected_status
        )

    if selected_category in {"wallets", "pens", "books", "other"}:
        items_query = items_query.filter(
            func.lower(func.trim(Item.category)) == selected_category
        )

    if search_query:
        search_pattern = f"%{search_query}%"
        items_query = items_query.filter(or_(
            Item.item_name.ilike(search_pattern),
            Item.category.ilike(search_pattern),
            Item.location.ilike(search_pattern),
            Item.description.ilike(search_pattern)
        ))

    if selected_sort == "old":
        items_query = items_query.order_by(Item.date.asc(), Item.item_id.asc())
    elif selected_sort == "alphabetical":
        items_query = items_query.order_by(
            Item.item_name.asc(),
            Item.item_id.asc()
        )
    else:
        selected_sort = "new"
        items_query = items_query.order_by(
            Item.date.desc(),
            Item.item_id.desc()
        )

    items = items_query.all()
    active_claims_by_item = {}
    if current_user.is_authenticated and current_user.role != "admin":
        active_claims = Claim.query.filter(
            Claim.claimant_id == current_user.user_id,
            Claim.status.in_(["pending", "more_info", "approved"])
        ).all()
        active_claims_by_item = {
            claim.item_id: claim
            for claim in active_claims
        }

    return render_template(
        "browse.html",
        items=items,
        active_claims_by_item=active_claims_by_item,
        search_query=search_query,
        selected_status=selected_status,
        selected_category=selected_category,
        selected_sort=selected_sort
    )


@items_bp.route("/report", methods=["GET", "POST"])
@login_required
def report():
    if request.method == "POST":
        item_name = request.form.get("item_name", "").strip()
        category = request.form.get("category", "").strip()
        status = request.form.get("status", "").strip().capitalize()
        location = request.form.get("location", "").strip()
        description = request.form.get("description", "").strip()
        date_value = request.form.get("date", "")

        if not all([
            item_name,
            category,
            status,
            location,
            description,
            date_value
        ]):
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("items.report"))

        if status not in ["Lost", "Found"]:
            flash("Please select a valid report type.", "error")
            return redirect(url_for("items.report"))

        try:
            item_date = datetime.strptime(date_value, "%Y-%m-%d").date()
        except ValueError:
            flash("Please enter a valid date.", "error")
            return redirect(url_for("items.report"))

        new_item = Item(
            item_name=item_name,
            category=category,
            status=status,
            location=location,
            date=item_date,
            description=description,
            reporter_id=current_user.user_id,
            report_status="pending",
            resolution_status="active"
        )

        try:
            image = request.files.get("item_image")
            if image and image.filename != "":
                result = cloudinary.uploader.upload(image, folder="findit")
                new_item.image_filename = result["secure_url"]

            db.session.add(new_item)
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Item report submission failed.")
            flash("Could not submit your report. Please try again.", "error")
            return redirect(url_for("items.report"))

        flash(
            "Your report has been submitted and is waiting for admin approval.",
            "success"
        )
        return redirect(url_for("items.browse"))

    return render_template("report.html")


@items_bp.route("/edit/<int:item_id>", methods=["GET", "POST"])
@admin_required
def edit_item(item_id):
    item = Item.query.get_or_404(item_id)

    if request.method == "POST":
        item.item_name = request.form["item_name"]
        item.category = request.form["category"]
        item.status = request.form["status"]
        item.location = request.form["location"]
        item.date = datetime.strptime(
            request.form["date"],
            "%Y-%m-%d"
        ).date()
        item.description = request.form["description"]

        image = request.files.get("item_image")
        if image and image.filename != "":
            result = cloudinary.uploader.upload(image, folder="findit")
            item.image_filename = result["secure_url"]

        db.session.commit()
        flash("Item updated successfully!", "success")
        return redirect(url_for("admin.admin_manage"))

    return render_template("admin/edit.html", item=item)


@items_bp.route("/delete/<int:item_id>", methods=["POST"])
@admin_required
def delete_item(item_id):
    item = Item.query.get_or_404(item_id)
    db.session.delete(item)
    db.session.commit()

    flash("Item deleted successfully!", "success")
    return redirect(url_for("admin.admin_manage"))
