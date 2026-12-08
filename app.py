import os

import click
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, flash, abort
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from functools import wraps
from datetime import datetime


from extensions import db
from models import Item, User

load_dotenv()

import cloudinary.uploader

app = Flask(__name__)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

# Secret key for flash messages and sessions
app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]

# Database configuration
database_url = os.environ["DATABASE_URL"]

if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql+psycopg://", 1
    )
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,

    "pool_recycle": 300,
}

# Initialise database
db.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

def admin_required(view_function):

    @wraps(view_function)
    @login_required
    def decorated_function(*args, **kwargs):

        if current_user.role != "admin":
            abort(403)

        return view_function(*args, **kwargs)

    return decorated_function

# Create database tables
with app.app_context():
    db.create_all()
    
    
@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        # Get data submitted through the registration form
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        # Check that all fields are filled
        if not name or not email or not password or not confirm_password:
            flash("Please fill in all fields.", "error")
            return redirect(url_for("register"))

        # Check whether both passwords match
        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("register"))

        # Require a minimum password length
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return redirect(url_for("register"))

        # Check whether this email is already registered
        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            flash("An account with this email already exists.", "error")
            return redirect(url_for("register"))

        # Create a new student account
        new_user = User(
            name=name,
            email=email,
            role="user"
        )

        # Hash the password before storing it
        new_user.set_password(password)

        # Save the new user in the database
        db.session.add(new_user)
        db.session.commit()

        flash("Account created successfully! Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        # Find the user using their email
        user = User.query.filter_by(email=email).first()

        # Check whether the user exists and password is correct
        if user and user.check_password(password):

            login_user(user)

            flash("Login successful!", "success")
            return redirect(url_for("home"))

        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    return render_template("login.html")

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/browse")
def browse():
    items = Item.query.all()
    return render_template("browse.html", items=items)


@app.route("/report", methods=["GET", "POST"])
@login_required
def report():

    if request.method == "POST":

        item_name = request.form.get("item_name")
        category = request.form.get("category")
        status = request.form.get("status")
        location = request.form.get("location")
        date = datetime.strptime(
            request.form.get("date"), "%Y-%m-%d"
        ).date()
        description = request.form.get("description")

        # Create the item first
        new_item = Item(
            item_name=item_name,
            category=category,
            status=status,
            location=location,
            date=date,
            description=description
        )

        db.session.add(new_item)
        db.session.commit()

        # Get the uploaded image
        image = request.files.get("item_image")

        if image and image.filename != "":
           
            result = cloudinary.uploader.upload(image, folder="findit")
            new_item.image_filename = result["secure_url"]
            db.session.commit()

        flash("Item reported successfully!")
        return redirect(url_for("browse"))

    # GET request: show the empty report form
    return render_template("report.html")

@app.route("/edit/<int:item_id>", methods=["GET", "POST"])
@admin_required
def edit_item(item_id):
    # Find the item using its unique ID
    item = Item.query.get_or_404(item_id)

    if request.method == "POST":

        # Update the existing item's information
        item.item_name = request.form["item_name"]
        item.category = request.form["category"]
        item.status = request.form["status"]
        item.location = request.form["location"]

        # Convert submitted date string into Python date
        item.date = datetime.strptime(
            request.form["date"], "%Y-%m-%d"
        ).date()

        item.description = request.form["description"]

        # Did the user choose a NEW image?
        image = request.files.get("item_image")

        if image and image.filename != "":
            result = cloudinary.uploader.upload(image, folder="findit")
            item.image_filename = result["secure_url"]
            
        # Save changes to database
        db.session.commit()

        flash("Item updated successfully!", "success")

        return redirect(url_for("browse"))

    # Display the edit form with existing information
    return render_template("edit.html", item=item)


@app.route("/delete/<int:item_id>", methods=["POST"])
@admin_required
def delete_item(item_id):

    # Find the item using its ID
    item = Item.query.get_or_404(item_id)

    # Delete the item from the database
    db.session.delete(item)

    # Save the deletion
    db.session.commit()

    # Show success message
    flash("Item deleted successfully!", "success")

    # Return to Browse Items
    return redirect(url_for("browse"))

@app.route("/logout", methods=["POST"])
@login_required
def logout():

    logout_user()

    flash("You have been logged out successfully.", "success")

    return redirect(url_for("login"))

@app.cli.command("create-admin")
def create_admin():

    name = click.prompt("Admin name")
    email = click.prompt("Admin email").strip().lower()
    password = click.prompt(
        "Admin password",
        hide_input=True,
        confirmation_prompt=True
    )

    user = User.query.filter_by(email=email).first()

    if user:
        user.role = "admin"
        user.set_password(password)
    else:
        user = User(
            name=name,
            email=email,
            role="admin"
        )
        user.set_password(password)
        db.session.add(user)

    db.session.commit()

    click.echo("Admin account created successfully!")

if __name__ == "__main__":
    app.run(debug=True)
