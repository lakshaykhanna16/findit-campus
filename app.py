import os

import click
import cloudinary
from dotenv import load_dotenv
from flask import Flask
from flask_login import LoginManager

from extensions import db
from models import User
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.claims import claims_bp
from routes.items import items_bp

load_dotenv()

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]

database_url = os.environ["DATABASE_URL"]
if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://",
        "postgresql+psycopg://",
        1
    )
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,
    "pool_recycle": 300
}

db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "auth.login"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


app.register_blueprint(auth_bp)
app.register_blueprint(items_bp)
app.register_blueprint(claims_bp)
app.register_blueprint(admin_bp)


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
        user = User(name=name, email=email, role="admin")
        user.set_password(password)
        db.session.add(user)

    db.session.commit()
    click.echo("Admin account created successfully!")


with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(debug=True)

