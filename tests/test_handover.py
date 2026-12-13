import re
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_login import LoginManager
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import Claim, Item, User
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.claims import HANDOVER_MAX_ATTEMPTS, claims_bp
from routes.items import items_bp
from utils.handover import decrypt_handover_code


class HandoverWorkflowTests(unittest.TestCase):
    def setUp(self):
        project_root = Path(__file__).resolve().parents[1]
        self.app = Flask(
            __name__,
            template_folder=str(project_root / "templates"),
            static_folder=str(project_root / "static"),
        )
        self.app.config.update(
            SECRET_KEY="handover-test-secret-key-that-is-long-enough",
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            TESTING=True,
        )
        db.init_app(self.app)

        login_manager = LoginManager()
        login_manager.init_app(self.app)

        @login_manager.user_loader
        def load_user(user_id):
            return db.session.get(User, int(user_id))

        @self.app.before_request
        def clear_cached_test_user():
            g.pop("_login_user", None)

        self.app.register_blueprint(auth_bp)
        self.app.register_blueprint(items_bp)
        self.app.register_blueprint(claims_bp)
        self.app.register_blueprint(admin_bp)

        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

        self.client = self.app.test_client()
        self.clients = [self.client]
        self.finder = self._create_user("Finder", "finder@example.test")
        self.claimant = self._create_user("Claimant", "claimant@example.test")
        self.other_user = self._create_user("Other", "other@example.test")
        self.second_finder = self._create_user(
            "Second Finder",
            "second-finder@example.test"
        )
        self.admin = self._create_user(
            "Admin",
            "admin@example.test",
            role="admin"
        )

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def _create_user(self, name, email, role="user"):
        user = User(
            name=name,
            email=email,
            role=role,
            password_hash="unused-test-password-hash",
        )
        db.session.add(user)
        db.session.commit()
        return user

    def _create_item(
        self,
        reporter=None,
        resolution_status="active",
        report_status="approved",
        item_name="Blue Wallet",
    ):
        item = Item(
            item_name=item_name,
            category="wallets",
            status="Found",
            location="Library",
            date=date(2026, 12, 1),
            description="Blue leather wallet",
            reporter_id=reporter.user_id if reporter else None,
            report_status=report_status,
            resolution_status=resolution_status,
        )
        db.session.add(item)
        db.session.commit()
        return item

    def _create_claim(self, item=None, status="pending"):
        item = item or self._create_item(self.finder)
        claim = Claim(
            item_id=item.item_id,
            claimant_id=self.claimant.user_id,
            contact_phone="555-0100",
            lost_date=date(2026, 11, 30),
            lost_location="Library",
            item_description="Blue wallet",
            unique_identifiers="Small scratch inside",
            status=status,
        )
        db.session.add(claim)
        db.session.commit()
        return claim

    def _login(self, user, client=None):
        client = client if client is not None else self.client
        if client not in self.clients:
            self.clients.append(client)
        with client.session_transaction() as session:
            session["_user_id"] = str(user.user_id)
            session["_fresh"] = True
        return client

    def _approve(self, claim):
        self._login(self.admin)
        self.client.get("/admin/claims")
        with self.client.session_transaction() as session:
            csrf_token = session["_handover_csrf_token"]
        response = self.client.post(
            f"/admin/claims/{claim.claim_id}/review",
            data={
                "action": "approve",
                "admin_notes": "",
                "csrf_token": csrf_token,
            },
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(claim)
        return claim

    def _verify_with_code(self, client, claim, code, follow_redirects=False):
        client.get("/my-handover")
        with client.session_transaction() as session:
            csrf_token = session["_handover_csrf_token"]
        return client.post(
            f"/handover/{claim.claim_id}/verify",
            data={"handover_code": code, "csrf_token": csrf_token},
            follow_redirects=follow_redirects,
        )

    def _claimant_code(self, claim):
        client = self._login(self.claimant, self.app.test_client())
        response = client.get("/my-claims")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'<code class="handover-code-value">([0-9]{6})</code>',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match)
        return match.group(1)

    def test_admin_approval_generates_private_code_for_claimant(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)

        self.assertEqual(claim.status, "approved")
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isascii() and code.isdigit())
        self.assertEqual(len(claim.handover_code_hash), 64)
        self.assertNotEqual(claim.handover_code_hash, code)
        self.assertNotIn(code, claim.handover_code_encrypted)
        self.assertIsNone(claim.handover_code_used_at)

        expires_at = claim.handover_code_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        self.assertAlmostEqual(
            (expires_at - datetime.now(timezone.utc)).total_seconds(),
            48 * 60 * 60,
            delta=5,
        )

        other_client = self._login(
            self.other_user,
            self.app.test_client()
        )
        self.assertNotIn(
            code,
            other_client.get("/my-claims").get_data(as_text=True),
        )

    def test_original_finder_can_redeem_code_only_once(self):
        claim = self._approve(self._create_claim())
        other_claim = self._create_claim(item=claim.item)
        code = self._claimant_code(claim)
        finder_client = self._login(self.finder, self.app.test_client())

        response = self._verify_with_code(finder_client, claim, code)
        self.assertEqual(response.status_code, 302)
        db.session.refresh(claim)
        db.session.refresh(claim.item)
        db.session.refresh(other_claim)
        self.assertEqual(claim.status, "completed")
        self.assertEqual(claim.item.resolution_status, "resolved")
        self.assertEqual(other_claim.status, "rejected")
        self.assertIsNotNone(claim.handover_code_used_at)
        self.assertIsNotNone(claim.handover_completed_at)
        self.assertIsNone(claim.handover_code_encrypted)
        claimant_client = self._login(
            self.claimant,
            self.app.test_client()
        )
        self.assertNotIn(
            code,
            claimant_client.get("/my-claims").get_data(as_text=True),
        )

        response = self._verify_with_code(finder_client, claim, code)
        self.assertEqual(response.status_code, 302)
        db.session.refresh(claim)
        self.assertEqual(claim.status, "completed")
        response = self._verify_with_code(finder_client, claim, code, True)
        self.assertIn(b"The handover could not be verified.", response.data)

    def test_unrelated_user_cannot_redeem_claim_code(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)
        other_client = self._login(
            self.other_user,
            self.app.test_client()
        )

        response = self._verify_with_code(other_client, claim, code)
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.handover_attempt_count, 0)
        self.assertNotIn(code, response.get_data(as_text=True))

    def test_finder_cannot_redeem_code_for_another_finders_item(self):
        second_item = self._create_item(self.second_finder)
        claim = self._approve(self._create_claim(item=second_item))
        code = self._claimant_code(claim)
        wrong_finder = self._login(self.finder, self.app.test_client())

        response = self._verify_with_code(wrong_finder, claim, code)
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.handover_attempt_count, 0)

    def test_code_is_bound_to_its_claim(self):
        first_claim = self._approve(self._create_claim())
        second_item = self._create_item(self.finder)
        second_claim = self._approve(self._create_claim(item=second_item))
        first_code = decrypt_handover_code(
            first_claim.claim_id,
            first_claim.handover_code_encrypted,
        )
        finder_client = self._login(self.finder, self.app.test_client())

        response = self._verify_with_code(
            finder_client,
            second_claim,
            first_code,
        )
        db.session.refresh(second_claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(second_claim.status, "approved")
        self.assertEqual(second_claim.handover_attempt_count, 1)

    def test_code_generation_retries_collisions_between_claims(self):
        first_item = self._create_item(self.finder)
        second_item = self._create_item(self.finder)
        first_claim = self._create_claim(item=first_item)
        second_claim = self._create_claim(item=second_item)

        with patch(
            "utils.handover.secrets.randbelow",
            side_effect=[111111, 111111, 222222],
        ):
            self._approve(first_claim)
            self._approve(second_claim)

        self.assertEqual(
            decrypt_handover_code(
                first_claim.claim_id,
                first_claim.handover_code_encrypted,
            ),
            "111111",
        )
        self.assertEqual(
            decrypt_handover_code(
                second_claim.claim_id,
                second_claim.handover_code_encrypted,
            ),
            "222222",
        )
        self.assertNotEqual(
            first_claim.handover_code_hash,
            second_claim.handover_code_hash,
        )

    def test_incorrect_code_is_rejected_and_attempt_is_counted(self):
        claim = self._approve(self._create_claim())
        correct_code = self._claimant_code(claim)
        incorrect_code = f"{(int(correct_code) + 1) % 1_000_000:06d}"
        finder_client = self._login(self.finder, self.app.test_client())

        response = self._verify_with_code(
            finder_client,
            claim,
            incorrect_code
        )
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.handover_attempt_count, 1)

    def test_verification_requires_a_csrf_token(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)
        finder_client = self._login(self.finder, self.app.test_client())
        finder_client.get("/my-handover")

        response = finder_client.post(
            f"/handover/{claim.claim_id}/verify",
            data={"handover_code": code},
        )
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.handover_attempt_count, 0)

    def test_repeated_incorrect_codes_lock_the_code(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)
        incorrect_code = f"{(int(code) + 1) % 1_000_000:06d}"
        finder_client = self._login(self.finder, self.app.test_client())

        for _ in range(HANDOVER_MAX_ATTEMPTS):
            self._verify_with_code(finder_client, claim, incorrect_code)

        db.session.refresh(claim)
        self.assertEqual(
            claim.handover_attempt_count,
            HANDOVER_MAX_ATTEMPTS,
        )
        claimant_client = self._login(
            self.claimant,
            self.app.test_client()
        )
        response = claimant_client.get("/my-claims")
        self.assertNotIn(code, response.get_data(as_text=True))
        self.assertIn(b"locked after too many attempts", response.data)

        self._verify_with_code(finder_client, claim, incorrect_code)
        db.session.refresh(claim)
        self.assertEqual(
            claim.handover_attempt_count,
            HANDOVER_MAX_ATTEMPTS,
        )

    def test_expired_code_is_hidden_and_rejected(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)
        claim.handover_code_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
        claimant_client = self._login(self.claimant, self.app.test_client())
        self.assertNotIn(
            code,
            claimant_client.get("/my-claims").get_data(as_text=True),
        )

        finder_client = self._login(self.finder, self.app.test_client())
        response = self._verify_with_code(finder_client, claim, code)
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.handover_attempt_count, 0)

    def test_pending_or_rejected_claim_cannot_be_completed(self):
        for status in ("pending", "rejected"):
            with self.subTest(status=status):
                claim = self._create_claim(status=status)
                finder_client = self._login(
                    self.finder,
                    self.app.test_client()
                )
                response = self._verify_with_code(
                    finder_client,
                    claim,
                    "123456"
                )
                db.session.refresh(claim)
                db.session.refresh(claim.item)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(claim.status, status)
                self.assertEqual(claim.item.resolution_status, "active")

    def test_resolved_item_cannot_be_claimed_or_completed(self):
        item = self._create_item(self.finder, resolution_status="resolved")
        claim = self._create_claim(item=item, status="approved")
        finder_client = self._login(self.finder, self.app.test_client())
        response = self._verify_with_code(
            finder_client,
            claim,
            "123456"
        )
        db.session.refresh(claim)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.status, "approved")

        claimant_client = self._login(self.claimant, self.app.test_client())
        response = claimant_client.post(
            f"/claim/{item.item_id}",
            data={
                "contact_phone": "555-0101",
                "lost_date": "2026-11-30",
                "lost_location": "Library",
                "item_description": "Blue wallet",
                "unique_identifiers": "Scratch inside",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Claim.query.filter_by(item_id=item.item_id).count(),
            1,
        )

    def test_database_failure_rolls_back_claim_and_item_together(self):
        claim = self._approve(self._create_claim())
        code = self._claimant_code(claim)
        finder_client = self._login(self.finder, self.app.test_client())

        with patch.object(
            db.session,
            "commit",
            side_effect=SQLAlchemyError("simulated commit failure"),
        ):
            response = self._verify_with_code(
                finder_client,
                claim,
                code
            )

        self.assertEqual(response.status_code, 302)
        db.session.refresh(claim)
        db.session.refresh(claim.item)
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.item.resolution_status, "active")
        self.assertIsNone(claim.handover_code_used_at)

    def test_admin_can_regenerate_code_only_for_approved_claim(self):
        with patch(
            "utils.handover.secrets.randbelow",
            side_effect=[111111, 222222],
        ):
            claim = self._approve(self._create_claim())
            first_code = self._claimant_code(claim)
            first_hash = claim.handover_code_hash
            claim.handover_code_expires_at = (
                datetime.now(timezone.utc) - timedelta(seconds=1)
            )
            db.session.commit()

            self._login(self.admin)
            self.client.get("/admin/claims")
            with self.client.session_transaction() as session:
                csrf_token = session["_handover_csrf_token"]
            response = self.client.post(
                f"/admin/claims/{claim.claim_id}/regenerate-code",
                data={"csrf_token": csrf_token},
            )
            self.assertEqual(response.status_code, 302)
            db.session.refresh(claim)
            second_code = self._claimant_code(claim)

        self.assertEqual(first_code, "111111")
        self.assertEqual(second_code, "222222")
        self.assertNotEqual(claim.handover_code_hash, first_hash)

        pending_claim = self._create_claim()
        admin_client = self._login(self.admin, self.app.test_client())
        admin_client.get("/admin/claims")
        with admin_client.session_transaction() as session:
            csrf_token = session["_handover_csrf_token"]
        response = admin_client.post(
            f"/admin/claims/{pending_claim.claim_id}/regenerate-code",
            data={"csrf_token": csrf_token},
        )
        db.session.refresh(pending_claim)
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(pending_claim.handover_code_hash)

    def test_existing_auth_report_moderation_claim_submission_and_review_work(self):
        self.finder.set_password("test-password-123")
        db.session.commit()
        login_client = self.app.test_client()
        response = login_client.post(
            "/login",
            data={
                "email": self.finder.email,
                "password": "test-password-123",
            },
        )
        self.assertEqual(response.status_code, 302)

        response = login_client.post(
            "/report",
            data={
                "item_name": "Calculator",
                "category": "other",
                "status": "found",
                "location": "Lecture Hall",
                "date": "2026-12-01",
                "description": "Scientific calculator",
            },
        )
        self.assertEqual(response.status_code, 302)
        item = Item.query.filter_by(item_name="Calculator").one()
        self.assertEqual(item.status, "Found")
        self.assertEqual(item.report_status, "pending")

        admin_client = self._login(self.admin, self.app.test_client())
        response = admin_client.post(
            f"/admin/review-item/{item.item_id}",
            data={"action": "approve"},
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(item)
        self.assertEqual(item.report_status, "approved")

        claimant_client = self._login(
            self.claimant,
            self.app.test_client()
        )
        response = claimant_client.post(
            f"/claim/{item.item_id}",
            data={
                "contact_phone": "555-0102",
                "lost_date": "2026-11-30",
                "lost_location": "Lecture Hall",
                "item_description": "Scientific calculator",
                "unique_identifiers": "Blue sticker",
            },
        )
        self.assertEqual(response.status_code, 302)
        claim = Claim.query.filter_by(item_id=item.item_id).one()
        self.assertEqual(claim.status, "pending")

        admin_client.get("/admin/claims")
        with admin_client.session_transaction() as session:
            csrf_token = session["_handover_csrf_token"]
        response = admin_client.post(
            f"/admin/claims/{claim.claim_id}/review",
            data={
                "action": "more_info",
                "admin_notes": "Add a serial number.",
                "csrf_token": csrf_token,
            },
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(claim)
        self.assertEqual(claim.status, "more_info")

    def test_admin_pages_only_show_browse_items_and_pending_requests(self):
        self._create_item(item_name="Browseable Item")
        self._create_item(
            item_name="Unapproved Item",
            report_status="pending",
        )
        self._create_item(
            item_name="Resolved Item",
            resolution_status="resolved",
        )
        self._create_item(
            item_name="Rejected Report",
            report_status="rejected",
        )

        admin_client = self._login(self.admin, self.app.test_client())

        manage_page = admin_client.get("/admin/manage").get_data(as_text=True)
        self.assertIn("Browseable Item", manage_page)
        self.assertNotIn("Unapproved Item", manage_page)
        self.assertNotIn("Resolved Item", manage_page)
        self.assertNotIn("Rejected Report", manage_page)

        reports_page = admin_client.get(
            "/admin/report-requests"
        ).get_data(as_text=True)
        self.assertIn("Unapproved Item", reports_page)
        self.assertNotIn("Browseable Item", reports_page)
        self.assertNotIn("Rejected Report", reports_page)

        browseable_item = Item.query.filter_by(
            item_name="Browseable Item"
        ).one()
        pending_claim = self._create_claim(
            item=browseable_item,
            status="pending",
        )
        approved_claim = self._create_claim(
            item=browseable_item,
            status="approved",
        )
        more_info_claim = self._create_claim(
            item=browseable_item,
            status="more_info",
        )

        claims_page = admin_client.get(
            "/admin/claims"
        ).get_data(as_text=True)
        self.assertIn(f"Claim #{pending_claim.claim_id}", claims_page)
        self.assertNotIn(f"Claim #{approved_claim.claim_id}", claims_page)
        self.assertNotIn(f"Claim #{more_info_claim.claim_id}", claims_page)


if __name__ == "__main__":
    unittest.main()
