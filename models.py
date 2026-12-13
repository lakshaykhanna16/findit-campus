
from extensions import db
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash


class User(UserMixin, db.Model):
    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    # Items reported by this user
    reported_items = db.relationship(
        "Item",
        foreign_keys="Item.reporter_id",
        back_populates="reporter"
    )

    # Claims submitted by this user
    submitted_claims = db.relationship(
        "Claim",
        foreign_keys="Claim.claimant_id",
        back_populates="claimant"
    )

    def get_id(self):
        return str(self.user_id)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Item(db.Model):
    __tablename__ = "items"

    item_id = db.Column(db.Integer, primary_key=True)

    # Existing item details
    item_name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    location = db.Column(db.String(150))
    date = db.Column(db.Date)
    description = db.Column(db.Text)
    image_filename = db.Column(db.String(255))

    # User who submitted the report
    reporter_id = db.Column(
        db.Integer,
        db.ForeignKey("users.user_id"),
        nullable=True
    )

    # Report moderation
    report_status = db.Column(
        db.String(20),
        nullable=False,
        default="pending"
    )

    reviewed_by = db.Column(
        db.Integer,
        db.ForeignKey("users.user_id"),
        nullable=True
    )

    # Item availability
    resolution_status = db.Column(
        db.String(20),
        nullable=False,
        default="active"
    )

    reporter = db.relationship(
        "User",
        foreign_keys=[reporter_id],
        back_populates="reported_items"
    )

    claims = db.relationship(
        "Claim",
        back_populates="item",
        cascade="all, delete-orphan"
    )


class Claim(db.Model):
    __tablename__ = "claims"

    claim_id = db.Column(db.Integer, primary_key=True)

    # Which item is being claimed?
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("items.item_id"),
        nullable=False
    )

    # Who is claiming it?
    claimant_id = db.Column(
        db.Integer,
        db.ForeignKey("users.user_id"),
        nullable=False
    )

    # Claim form information
    contact_phone = db.Column(db.String(20))
    lost_date = db.Column(db.Date)
    lost_location = db.Column(db.String(200))
    item_description = db.Column(db.Text, nullable=False)
    unique_identifiers = db.Column(db.Text, nullable=False)
    additional_info = db.Column(db.Text)

    # Supporting evidence
    evidence_image = db.Column(db.String(500))

    # Claim review
    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending"
    )

    admin_notes = db.Column(db.Text)

    reviewed_by = db.Column(
        db.Integer,
        db.ForeignKey("users.user_id"),
        nullable=True
    )

    handover_code_hash = db.Column(
        db.String(64),
        unique=True,
        nullable=True
    )
    handover_code_encrypted = db.Column(db.Text)
    handover_code_expires_at = db.Column(db.DateTime(timezone=True))
    handover_code_used_at = db.Column(db.DateTime(timezone=True))
    handover_completed_at = db.Column(db.DateTime(timezone=True))
    handover_attempt_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0"
    )

    created_at = db.Column(
        db.DateTime,
        server_default=db.func.now()
    )

    item = db.relationship(
        "Item",
        back_populates="claims"
    )

    claimant = db.relationship(
        "User",
        foreign_keys=[claimant_id],
        back_populates="submitted_claims"
    )
