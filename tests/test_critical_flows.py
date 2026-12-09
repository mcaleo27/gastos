"""Regression tests for invitation security and Premium fail-closed behavior."""
import os
import unittest
from unittest.mock import patch
from datetime import date
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from sqlalchemy.dialects import postgresql

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "gastos-test-secret"
os.environ["APP_BASE_URL"] = "https://gastos.example.test"
os.environ["PAYMENT_MODE"] = "live"
for key in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM"):
    os.environ[key] = ""

import app as gastos


class CriticalFlowTests(unittest.TestCase):
    def setUp(self):
        with gastos.app.app_context():
            gastos.db.drop_all()
            gastos.db.create_all()
        self.client = gastos.app.test_client()
        owner = self.client.post("/api/signup", json={
            "name": "Owner", "email": "owner@example.com", "password": "password123"
        })
        self.owner_headers = {"Authorization": f"Bearer {owner.json['token']}"}
        self.client.post("/api/family", headers=self.owner_headers, json={"name": "Test Family"})

    def test_health_endpoint_checks_database_and_returns_ready(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"status": "ok"})

    def test_profile_edit_photo_email_and_password(self):
        initial = self.client.get("/api/profile", headers=self.owner_headers)
        self.assertEqual(initial.json["name"], "Owner")
        png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j0ioAAAAASUVORK5CYII="
        wrong_password = self.client.put("/api/profile", headers=self.owner_headers, json={
            "name": "Updated Owner", "email": "new-owner@example.com", "current_password": "wrong",
        })
        self.assertEqual(wrong_password.status_code, 403)
        saved = self.client.put("/api/profile", headers=self.owner_headers, json={
            "name": "Updated Owner", "email": "new-owner@example.com", "current_password": "password123",
            "avatar_data": png,
        })
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json["avatar_data"], png)
        self.assertEqual(self.client.get("/api/profile", headers=self.owner_headers).status_code, 200)
        self.assertEqual(self.client.put("/api/profile", headers=self.owner_headers,
            json={"avatar_data": "data:image/svg+xml,<svg onload=alert(1)>"}).status_code, 400)
        changed_password = self.client.put("/api/profile", headers=self.owner_headers, json={
            "current_password": "password123", "new_password": "changed-password",
        })
        self.assertEqual(changed_password.status_code, 200)
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).status_code, 401)
        new_headers = {"Authorization": f"Bearer {changed_password.json['token']}"}
        self.assertEqual(self.client.get("/api/profile", headers=new_headers).json["email"], "new-owner@example.com")

    def test_new_family_starts_free_and_upgrade_never_grants_premium(self):
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")
        response = self.client.post("/api/upgrade", headers=self.owner_headers)
        self.assertEqual(response.status_code, 410)
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")

    def test_demo_checkout_records_outcomes_and_only_success_grants_a_term(self):
        with patch.dict(os.environ, {"PAYMENT_MODE": "demo", "DEMO_PAYMENTS": ""}):
            self.assertEqual(self.client.post("/api/upgrade", headers=self.owner_headers).status_code, 410)
            failed = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "annual", "payment_method": "maya", "idempotency_key": "demo-failed-annual",
            })
            self.assertEqual(failed.status_code, 200)
            payment_id = failed.json["payment_id"]
            repeated = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "annual", "payment_method": "maya", "idempotency_key": "demo-failed-annual",
            })
            self.assertEqual(repeated.json["payment_id"], payment_id)
            self.assertEqual(failed.json["amount"], 999)
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")
            failed_result = self.client.post(f"/api/subscriptions/payments/{payment_id}/process",
                headers=self.owner_headers, json={"outcome": "failed"})
            self.assertEqual(failed_result.json["payment"]["status"], "failed")
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")

            waiting = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "monthly", "payment_method": "gcash", "idempotency_key": "demo-pending-monthly",
            })
            waiting_id = waiting.json["payment_id"]
            pending_result = self.client.post(f"/api/subscriptions/payments/{waiting_id}/process",
                headers=self.owner_headers, json={"outcome": "pending"})
            self.assertEqual(pending_result.json["payment"]["status"], "pending")
            resumed = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "monthly", "payment_method": "gcash", "idempotency_key": "demo-resume-monthly",
            })
            self.assertEqual(resumed.json["payment_id"], waiting_id)
            canceled_result = self.client.post(f"/api/subscriptions/payments/{waiting_id}/process",
                headers=self.owner_headers, json={"outcome": "cancelled"})
            self.assertEqual(canceled_result.json["payment"]["status"], "cancelled")
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")

            paid = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "annual", "payment_method": "card", "idempotency_key": "demo-paid-annual",
            })
            payment_id = paid.json["payment_id"]
            success = self.client.post(f"/api/subscriptions/payments/{payment_id}/process",
                headers=self.owner_headers, json={"outcome": "success"})
            self.assertEqual(success.status_code, 200)
            receipt = success.json["payment"]
            self.assertEqual(receipt["status"], "succeeded")
            self.assertIn("GST-DEMO-", receipt["reference"])
            self.assertEqual(date.fromisoformat(receipt["expires_at"]),
                             gastos.add_subscription_period(date.fromisoformat(receipt["start_date"]), "annual"))
            replay = self.client.post(f"/api/subscriptions/payments/{payment_id}/process",
                headers=self.owner_headers, json={"outcome": "failed"})
            self.assertTrue(replay.json["duplicate"])
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "premium")

            cancelled = self.client.post("/api/subscriptions/cancel", headers=self.owner_headers)
            self.assertEqual(cancelled.status_code, 200)
            self.assertTrue(cancelled.json["active"])
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "premium")
            with gastos.app.app_context():
                subscription = gastos.Subscription.query.filter_by(payment_mode="demo", status="cancelled").order_by(gastos.Subscription.id.desc()).first()
                subscription.expires_at = gastos.app_today()
                gastos.db.session.commit()
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")
            self.assertEqual(self.client.get("/api/export", headers=self.owner_headers).status_code, 403)

    def test_only_family_owner_can_purchase_or_confirm_demo_payment(self):
        with gastos.app.app_context():
            family = gastos.Family.query.one()
            member = gastos.User(name="Member", email="billing-member@example.com",
                pw=gastos.generate_password_hash("password123"), family_id=family.id, role="Member")
            gastos.db.session.add(member)
            gastos.db.session.commit()
            member_id = member.id
        member_login = self.client.post("/api/signin", json={"email": "billing-member@example.com", "password": "password123"})
        member_headers = {"Authorization": f"Bearer {member_login.json['token']}"}
        with patch.dict(os.environ, {"PAYMENT_MODE": "demo", "DEMO_PAYMENTS": ""}):
            checkout = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "monthly", "payment_method": "gcash", "idempotency_key": "owner-pending-payment",
            })
            self.assertEqual(self.client.post("/api/subscriptions/checkout", headers=member_headers, json={
                "period": "monthly", "payment_method": "gcash",
            }).status_code, 403)
            self.assertEqual(self.client.post(f"/api/subscriptions/payments/{checkout.json['payment_id']}/process",
                headers=member_headers, json={"outcome": "success"}).status_code, 403)

    def test_explicit_production_demo_mode_works_without_any_paymongo_configuration(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production", "SECRET_KEY": "a" * 48,
            "DATABASE_URL": "postgresql://demo:demo@example.test/gastos",
            "APP_BASE_URL": "https://gastos.example.test", "PAYMENT_MODE": "demo",
        }, clear=True):
            self.assertEqual(gastos.runtime_config()[0], "production")
        payment_env = {
            "PAYMENT_MODE": "demo", "DEMO_PAYMENTS": "", "PAYMENT_PROVIDER": "",
            "PAYMENT_PROVIDER_SECRET": "", "PAYMENT_PUBLIC_KEY": "", "PAYMONGO_WEBHOOK_SECRET": "",
            "PAYMONGO_PLAN_MONTHLY_ID": "", "PAYMONGO_PLAN_ANNUAL_ID": "",
        }
        with patch.dict(os.environ, payment_env, clear=False), patch.object(gastos, "APP_ENV", "production"), \
                patch("app.paymongo_request", side_effect=AssertionError("Demo mode must not call PayMongo")):
            status = self.client.get("/api/subscriptions/status", headers=self.owner_headers)
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json["configured_mode"], "demo")
            self.assertFalse(status.json["demo_test_outcomes"])
            self.assertEqual(self.client.get("/api/export", headers=self.owner_headers).status_code, 403)

            cancel_checkout = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "monthly", "payment_method": "maya", "idempotency_key": "hosted-demo-cancel-test",
            })
            cancel_id = cancel_checkout.json["payment_id"]
            canceled = self.client.post(f"/api/subscriptions/payments/{cancel_id}/process",
                headers=self.owner_headers, json={"outcome": "cancelled"})
            self.assertEqual(canceled.json["payment"]["status"], "cancelled")
            self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")

            checkout = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers, json={
                "period": "monthly", "payment_method": "gcash", "idempotency_key": "hosted-demo-no-provider",
            })
            self.assertEqual(checkout.status_code, 200)
            payment_id = checkout.json["payment_id"]
            failed = self.client.post(f"/api/subscriptions/payments/{payment_id}/process",
                headers=self.owner_headers, json={"outcome": "failed"})
            self.assertEqual(failed.status_code, 403)
            self.assertEqual(self.client.post(f"/api/subscriptions/payments/{payment_id}/process",
                headers=self.owner_headers, json={"outcome": "success"}).status_code, 200)

            me = self.client.get("/api/me", headers=self.owner_headers)
            self.assertEqual(me.json["family"]["limit"], 10)
            self.assertEqual(self.client.get("/api/export", headers=self.owner_headers).status_code, 200)
            history = self.client.get("/api/subscriptions/payments", headers=self.owner_headers)
            self.assertEqual(len(history.json), 2)
            self.assertEqual({row["status"] for row in history.json}, {"succeeded", "cancelled"})

    def test_invitation_survives_refresh_resend_rotates_link_and_accepts_once(self):
        created = self.client.post("/api/invite", headers=self.owner_headers, json={"email": "member@example.com"})
        self.assertEqual(created.status_code, 200)
        invitation = created.json["invitation"]
        self.assertEqual(invitation["delivery"], "manual_share")
        token = invitation["link"].split("invite=", 1)[1]
        self.assertEqual(self.client.get(f"/api/invitations/{token}").status_code, 200)
        persisted = self.client.get("/api/me", headers=self.owner_headers).json["family"]["invites"][0]
        self.assertEqual(persisted["link"], invitation["link"])

        resent = self.client.post(f"/api/invitations/{invitation['id']}/resend", headers=self.owner_headers)
        replacement = resent.json["link"].split("invite=", 1)[1]
        self.assertEqual(self.client.get(f"/api/invitations/{token}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/invitations/{replacement}").status_code, 200)

        member = self.client.post("/api/signup", json={
            "name": "Member", "email": "member@example.com", "password": "password123"
        })
        member_headers = {"Authorization": f"Bearer {member.json['token']}"}
        self.assertIsNone(self.client.get("/api/me", headers=member_headers).json["family"])
        accept_url = f"/api/invitations/{replacement}/accept"
        self.assertEqual(self.client.post(accept_url, headers=member_headers).status_code, 200)
        self.assertEqual(self.client.post(accept_url, headers=member_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/me", headers=member_headers).json["family"]["name"], "Test Family")

    def test_signup_with_invitation_joins_the_invited_family_atomically(self):
        created = self.client.post("/api/invite", headers=self.owner_headers,
                                   json={"email": "new-member@example.com"})
        token = created.json["invitation"]["link"].split("invite=", 1)[1]
        wrong_email = self.client.post("/api/signup", json={
            "name": "Wrong", "email": "wrong@example.com", "password": "password123",
            "invite_token": token,
        })
        self.assertEqual(wrong_email.status_code, 403)
        with gastos.app.app_context():
            self.assertIsNone(gastos.User.query.filter_by(email="wrong@example.com").first())
        accepted = self.client.post("/api/signup", json={
            "name": "New Member", "email": "new-member@example.com", "password": "password123",
            "invite_token": token,
        })
        self.assertEqual(accepted.status_code, 200)
        headers = {"Authorization": f"Bearer {accepted.json['token']}"}
        member = self.client.get("/api/me", headers=headers).json
        self.assertEqual(member["family"]["name"], "Test Family")
        self.assertFalse(member["family"]["owner"])
        self.assertEqual(member["family"]["role"], "Member")
        self.assertEqual(next(m["role"] for m in member["family"]["members"]
                              if m["name"] == "New Member"), "Member")
        self.assertEqual(self.client.get(f"/api/invitations/{token}").status_code, 404)

    def test_invitation_url_uses_configured_public_origin_and_missing_config_does_not_save(self):
        made = self.client.post("/api/invite", headers=self.owner_headers,
                                json={"email": "url-member@example.com"})
        self.assertTrue(made.json["invitation"]["link"].startswith("https://gastos.example.test/?invite="))
        with patch.dict(os.environ, {"APP_BASE_URL": ""}):
            missing = self.client.post("/api/invite", headers=self.owner_headers,
                                       json={"email": "no-link@example.com"})
        self.assertEqual(missing.status_code, 503)
        with gastos.app.app_context():
            self.assertIsNone(gastos.Invite.query.filter_by(email="no-link@example.com").first())

    def test_email_failure_is_reported_and_persisted_for_retry_ui(self):
        with patch("app.send_invitation_email", return_value="failed"):
            response = self.client.post("/api/invite", headers=self.owner_headers,
                                        json={"email": "delivery-failed@example.com"})
        self.assertEqual(response.json["invitation"]["delivery"], "failed")
        with gastos.app.app_context():
            stored = gastos.Invite.query.filter_by(email="delivery-failed@example.com").first()
            self.assertEqual(stored.delivery_status, "failed")
            self.assertIsNotNone(stored.delivery_attempted_at)

    def test_email_contains_html_button_and_plain_text_fallback(self):
        created = self.client.post("/api/invite", headers=self.owner_headers,
                                   json={"email": "html-member@example.com"})
        with gastos.app.app_context():
            invite = gastos.Invite.query.filter_by(email="html-member@example.com").one()
        link = created.json["invitation"]["link"]

        class FakeSMTP:
            def __init__(self, *args, **kwargs): self.message = None
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def ehlo(self): pass
            def starttls(self, **kwargs): pass
            def login(self, *args): pass
            def send_message(self, message): self.message = message

        fake = FakeSMTP()
        with patch.dict(os.environ, {"SMTP_HOST": "smtp.example.test", "SMTP_PORT": "587",
                                     "SMTP_USERNAME": "test-login", "SMTP_PASSWORD": "test-secret",
                                     "SMTP_FROM": "noreply@example.test"}), patch("app.smtplib.SMTP", return_value=fake):
            with gastos.app.app_context():
                result = gastos.send_invitation_email(invite, link)
        self.assertEqual(result, "sent")
        self.assertTrue(fake.message.is_multipart())
        self.assertIn("Accept Family Invitation", fake.message.get_payload()[1].get_content())
        self.assertIn("Invitation link:", fake.message.get_payload()[1].get_content())
        self.assertIn(link, fake.message.get_payload()[0].get_content())

    def test_invited_member_has_limited_family_management_and_transaction_access(self):
        self.client.post("/api/transactions", headers=self.owner_headers, json={
            "kind": "expense", "amount": 20, "category": "Food", "note": "Owner purchase",
        })
        invite = self.client.post("/api/invite", headers=self.owner_headers,
                                  json={"email": "limited-member@example.com"}).json["invitation"]
        token = invite["link"].split("invite=", 1)[1]
        signup = self.client.post("/api/signup", json={"name": "Limited Member",
            "email": "limited-member@example.com", "password": "password123", "invite_token": token})
        member_headers = {"Authorization": f"Bearer {signup.json['token']}"}
        owner_tx_id = self.client.get("/api/transactions", headers=self.owner_headers).json[0]["id"]
        self.client.post("/api/transactions", headers=member_headers, json={
            "kind": "expense", "amount": 15, "category": "Food", "note": "Member purchase",
        })
        member_rows = self.client.get("/api/transactions", headers=member_headers).json
        own_row = next(row for row in member_rows if row["member"] == "Limited Member")
        other_row = next(row for row in member_rows if row["member"] == "Owner")
        self.assertTrue(own_row["can_edit"])
        self.assertFalse(other_row["can_edit"])
        self.assertEqual(self.client.put(f"/api/transactions/{owner_tx_id}", headers=member_headers,
            json={"kind": "expense", "amount": 25, "category": "Food", "date": date.today().isoformat()}).status_code, 403)
        self.client.post("/api/bills", headers=self.owner_headers, json={
            "name": "Internet", "amount": 50, "due": date.today().isoformat(),
        })
        self.assertEqual(self.client.post("/api/bills", headers=member_headers,
            json={"name": "Unauthorized bill", "amount": 1, "due": date.today().isoformat()}).status_code, 403)
        self.assertEqual(self.client.get("/api/bills", headers=member_headers).status_code, 200)
        with gastos.app.app_context():
            bill_id = gastos.Bill.query.filter_by(name="Internet").one().id
        self.assertEqual(self.client.post(f"/api/bills/{bill_id}/pay", headers=member_headers).status_code, 403)
        self.assertEqual(self.client.post("/api/budgets", headers=member_headers,
            json={"category": "Food", "monthly_limit": 100}).status_code, 403)
        self.assertEqual(self.client.post("/api/goals", headers=member_headers,
            json={"name": "Emergency fund", "target": 500}).status_code, 403)

    def test_non_owner_cannot_read_invitation_links_or_invitee_emails(self):
        first = self.client.post("/api/invite", headers=self.owner_headers,
                                 json={"email": "member@example.com"}).json["invitation"]
        signup = self.client.post("/api/signup", json={
            "name": "Member", "email": "member@example.com", "password": "password123",
            "invite_token": first["link"].split("invite=", 1)[1],
        })
        member_headers = {"Authorization": f"Bearer {signup.json['token']}"}
        self.client.post("/api/invite", headers=self.owner_headers,
                         json={"email": "pending@example.com"})

        owner_view = self.client.get("/api/me", headers=self.owner_headers).json
        pending = next(i for i in owner_view["family"]["invites"] if i["email"] == "pending@example.com")
        self.assertEqual(pending["status"], "pending")
        self.assertTrue(pending["link"])

        member_view = self.client.get("/api/me", headers=member_headers).json
        self.assertEqual(member_view["family"]["invites"], [])
        self.assertNotIn("pending@example.com", str(member_view))

    def test_dashboard_budget_progress_and_transaction_crud_are_family_scoped(self):
        created = self.client.post("/api/transactions", headers=self.owner_headers, json={
            "kind": "expense", "amount": 200, "category": "Food", "note": "Groceries",
            "date": date.today().isoformat(),
        })
        self.assertEqual(created.status_code, 200)
        budget = self.client.post("/api/budgets", headers=self.owner_headers,
                                  json={"category": "Food", "monthly_limit": 250})
        self.assertEqual(budget.status_code, 200)
        dashboard = self.client.get("/api/dashboard", headers=self.owner_headers).json
        self.assertEqual(dashboard["category_totals"]["Food"], 200)
        self.assertEqual(dashboard["budgets"][0]["status"], "approaching")
        self.assertEqual(dashboard["recent"][0]["member"], "Owner")
        tx = self.client.get("/api/transactions", headers=self.owner_headers).json[0]
        changed = self.client.put(f"/api/transactions/{tx['id']}", headers=self.owner_headers,
                                  json={"kind": "expense", "amount": 300, "category": "Food",
                                        "note": "Updated groceries", "date": tx["date"]})
        self.assertEqual(changed.status_code, 200)
        report = self.client.get("/api/reports", headers=self.owner_headers).json
        self.assertEqual(report["category_totals"]["Food"], 300)
        self.assertEqual(self.client.delete(f"/api/transactions/{tx['id']}", headers=self.owner_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/transactions", headers=self.owner_headers).json, [])

    def test_report_month_year_filters_and_invalid_period(self):
        today = date.today()
        previous_year = date(today.year-1, 2, 10)
        for amount, when in ((100, today.replace(day=1)), (250, previous_year)):
            self.client.post("/api/transactions",headers=self.owner_headers,json={
                "kind":"expense","amount":amount,"category":"Food","date":when.isoformat()})
        chosen=self.client.get(f"/api/reports?month=2&year={today.year-1}",headers=self.owner_headers).json
        self.assertEqual(chosen["month"]["expense"],250)
        self.assertEqual(chosen["year"]["expense"],250)
        self.assertEqual(chosen["selected"],{"year":today.year-1,"month":2})
        historical_dashboard=self.client.get(f"/api/dashboard?month=2&year={today.year-1}",headers=self.owner_headers).json
        self.assertEqual(historical_dashboard["expense"],250)
        self.assertEqual(historical_dashboard["selected"],{"year":today.year-1,"month":2})
        self.assertEqual(self.client.get("/api/reports?month=13&year=2025",headers=self.owner_headers).status_code,400)

    def test_member_expense_attribution_and_spending_limit_permissions(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"dependent@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Dependent","email":"dependent@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member={"Authorization":f"Bearer {signup.json['token']}"}
        member_id=self.client.get("/api/me",headers=member).json["id"]
        self.assertEqual(self.client.post("/api/family/allocations",headers=self.owner_headers,json={"member_id":member_id,"kind":"budget","name":"School allowance","amount":500,"frequency":"weekly","start_date":date.today().isoformat()}).status_code,200)
        expense=self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"expense","amount":120,"category":"Tuition","note":"School supplies","responsible_id":member_id,"date":date.today().isoformat()})
        self.assertEqual(expense.status_code,200)
        overview=self.client.get(f"/api/family/members/{member_id}/financials",headers=self.owner_headers).json
        self.assertEqual(overview["month"]["spent"],120)
        limits=self.client.get(f"/api/family/allocations?member_id={member_id}",headers=member).json
        self.assertEqual((limits[0]["spent"],limits[0]["remaining"]),(120,380))
        owner_id=self.client.get("/api/me",headers=self.owner_headers).json["id"]
        self.assertEqual(self.client.get(f"/api/family/members/{owner_id}/financials",headers=member).status_code,403)

    def test_funded_allowance_request_approval_moves_money_without_income_or_expense(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"allowance@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Dependent","email":"allowance@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member={"Authorization":f"Bearer {signup.json['token']}"}
        owner_wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={"kind":"cash","name":"Family cash","opening_balance":1000}).json["id"]
        child_wallet=self.client.post("/api/wallets",headers=member,json={"kind":"cash","name":"Allowance wallet","opening_balance":0}).json["id"]
        denied=self.client.post("/api/family/allowance-requests",headers=member,json={"type":"funded","amount":250,"reason":"Bus fare","target_wallet_id":owner_wallet})
        self.assertEqual(denied.status_code,403)
        request=self.client.post("/api/family/allowance-requests",headers=member,json={"type":"funded","amount":250,"reason":"Bus fare","target_wallet_id":child_wallet})
        self.assertEqual(request.status_code,200)
        self.assertEqual(self.client.post(f"/api/family/allowance-requests/{request.json['id']}/decision",headers=member,json={"decision":"approve","from_wallet_id":owner_wallet}).status_code,403)
        approved=self.client.post(f"/api/family/allowance-requests/{request.json['id']}/decision",headers=self.owner_headers,json={"decision":"approve","from_wallet_id":owner_wallet})
        self.assertEqual(approved.status_code,200)
        owner_balances=self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]
        member_balances=self.client.get("/api/wallets",headers=member).json["wallets"]
        self.assertEqual(next(w["balance"] for w in owner_balances if w["id"]==owner_wallet),750)
        self.assertEqual(next(w["balance"] for w in member_balances if w["id"]==child_wallet),250)
        self.assertEqual(self.client.get("/api/dashboard",headers=self.owner_headers).json["income"],0)
        self.assertEqual(self.client.get("/api/dashboard",headers=self.owner_headers).json["expense"],0)
        self.assertEqual(self.client.get("/api/wallet-transfers",headers=member).json[0]["to_wallet"],"Allowance wallet")

    def test_transaction_history_date_member_category_filters(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"filter-member@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Filter Member","email":"filter-member@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member_id=self.client.get("/api/me",headers={"Authorization":f"Bearer {signup.json['token']}"}).json["id"]
        today=date.today(); older=today-timedelta(days=40)
        for amount,category,who,when in ((10,"Food",member_id,today),(20,"Transport",member_id,today),(30,"Food",None,older)):
            self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"expense","amount":amount,"category":category,"responsible_id":who,"date":when.isoformat()})
        filtered=self.client.get(f"/api/transactions?start={today.isoformat()}&member_id={member_id}&category=Food",headers=self.owner_headers)
        self.assertEqual([(x["amount"],x["category"]) for x in filtered.json],[(10,"Food")])
        self.assertEqual(self.client.get(f"/api/transactions?start={today.isoformat()}&end={older.isoformat()}",headers=self.owner_headers).status_code,400)

    def test_family_spending_overview_reconciles_shared_and_member_expenses(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"overview-member@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Overview Member","email":"overview-member@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member_id=self.client.get("/api/me",headers={"Authorization":f"Bearer {signup.json['token']}"}).json["id"]
        when=date.today()
        self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"expense","amount":75,"category":"School","responsible_id":member_id,"date":when.isoformat()})
        with gastos.app.app_context():
            owner=gastos.User.query.filter_by(email="owner@example.com").one()
            gastos.db.session.add(gastos.Tx(family_id=owner.family_id,user_id=owner.id,responsible_id=None,kind="expense",amount=25,category="Household",note="Shared",date=when,status="approved"))
            gastos.db.session.commit()
        overview=self.client.get(f"/api/family/financial-overview?month={when.month}&year={when.year}",headers=self.owner_headers)
        self.assertEqual(overview.status_code,200)
        self.assertEqual((overview.json["total"],overview.json["member_total"],overview.json["shared"]),(100,75,25))
        member_headers={"Authorization":f"Bearer {signup.json['token']}"}
        self.assertEqual(self.client.get("/api/family/financial-overview",headers=member_headers).status_code,403)

    def test_expired_invite_can_be_resent_and_other_family_cannot_see_transactions(self):
        created = self.client.post("/api/invite", headers=self.owner_headers,
                                   json={"email": "expiry-member@example.com"})
        invite_id = created.json["invitation"]["id"]
        with gastos.app.app_context():
            invitation = gastos.db.session.get(gastos.Invite, invite_id)
            invitation.expires_at = datetime.utcnow() - timedelta(seconds=1)
            gastos.db.session.commit()
        self.assertEqual(self.client.get(f"/api/invitations/{created.json['invitation']['link'].split('invite=')[1]}").status_code, 404)
        resent = self.client.post(f"/api/invitations/{invite_id}/resend", headers=self.owner_headers)
        self.assertEqual(resent.status_code, 200)
        self.assertEqual(self.client.get(f"/api/invitations/{resent.json['link'].split('invite=')[1]}").status_code, 200)

        other = self.client.post("/api/signup", json={"name": "Other", "email": "other-family@example.com", "password": "password123"})
        headers = {"Authorization": f"Bearer {other.json['token']}"}
        self.client.post("/api/family", headers=headers, json={"name": "Different Family"})
        self.assertEqual(self.client.post("/api/transactions", headers=self.owner_headers,
                         json={"kind": "income", "amount": 50, "category": "Allowance"}).status_code, 400)
        self.assertEqual(self.client.get("/api/transactions", headers=headers).json, [])

    def test_password_reset_uses_single_use_expiring_token_without_email_enumeration(self):
        with patch("app.send_password_reset_email", return_value="sent") as send_email:
            response = self.client.post("/api/password-reset/request", json={"email": "owner@example.com"})
            self.assertEqual(response.status_code, 200)
            link = send_email.call_args.args[1]
        token = parse_qs(urlsplit(link).query)["reset"][0]
        changed = self.client.post("/api/password-reset/complete", json={"token": token, "password": "newpassword123"})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).status_code, 401)
        self.assertEqual(self.client.post("/api/signin", json={"email": "owner@example.com", "password": "password123"}).status_code, 401)
        self.assertEqual(self.client.post("/api/signin", json={"email": "owner@example.com", "password": "newpassword123"}).status_code, 200)
        self.assertEqual(self.client.post("/api/password-reset/complete", json={"token": token, "password": "anotherpass123"}).status_code, 400)
        with patch("app.send_password_reset_email") as no_account_email:
            unknown = self.client.post("/api/password-reset/request", json={"email": "unknown@example.com"})
            self.assertEqual(unknown.json, response.json)
            no_account_email.assert_not_called()

    def test_signin_is_rate_limited_per_account(self):
        for _ in range(gastos.SIGNIN_EMAIL_LIMIT[0]):
            response = self.client.post("/api/signin", json={
                "email": "owner@example.com", "password": "wrong-password",
            })
            self.assertEqual(response.status_code, 401)
        blocked = self.client.post("/api/signin", json={
            "email": "owner@example.com", "password": "password123",
        })
        self.assertEqual(blocked.status_code, 429)
        self.assertTrue(blocked.headers.get("Retry-After"))

    def test_password_reset_rate_limit_keeps_generic_response(self):
        with patch("app.send_password_reset_email", return_value="sent") as send_email:
            responses = [
                self.client.post("/api/password-reset/request", json={"email": "owner@example.com"})
                for _ in range(gastos.RESET_EMAIL_LIMIT[0] + 1)
            ]
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual({response.json["message"] for response in responses}, {gastos.PASSWORD_RESET_MESSAGE})
        self.assertEqual(send_email.call_count, 1)
        with gastos.app.app_context():
            self.assertGreater(
                gastos.consume_rate_limit("reset-email", "owner@example.com", *gastos.RESET_EMAIL_LIMIT), 0
            )

    def test_signup_is_rate_limited_per_ip(self):
        for index in range(gastos.SIGNUP_IP_LIMIT[0] - 1):
            response = self.client.post("/api/signup", json={
                "name": f"Signup {index}", "email": f"signup-{index}@example.com",
                "password": "password123",
            })
            self.assertEqual(response.status_code, 200)
        blocked = self.client.post("/api/signup", json={
            "name": "Blocked", "email": "blocked-signup@example.com", "password": "password123",
        })
        self.assertEqual(blocked.status_code, 429)

    def test_rate_limit_counter_is_enforced(self):
        with gastos.app.app_context():
            for _ in range(2):
                self.assertIsNone(gastos.consume_rate_limit("test-limit", "value", 2, 60))
            self.assertGreater(gastos.consume_rate_limit("test-limit", "value", 2, 60), 0)

    def test_invitation_requires_matching_email_and_owner_to_revoke(self):
        created = self.client.post("/api/invite", headers=self.owner_headers, json={"email": "intended@example.com"})
        invitation = created.json["invitation"]
        token = invitation["link"].split("invite=", 1)[1]
        other = self.client.post("/api/signup", json={
            "name": "Other", "email": "other@example.com", "password": "password123"
        })
        other_headers = {"Authorization": f"Bearer {other.json['token']}"}
        self.client.post("/api/family", headers=other_headers, json={"name": "Other Family"})
        self.assertEqual(self.client.post(f"/api/invitations/{token}/accept", headers=other_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/invitations/{invitation['id']}/revoke", headers=other_headers).status_code, 404)
        self.assertEqual(self.client.post(f"/api/invitations/{invitation['id']}/revoke", headers=self.owner_headers).status_code, 200)
        self.assertEqual(self.client.get(f"/api/invitations/{token}").status_code, 404)

    def test_savings_contributions_record_history_and_stop_at_target(self):
        self.assertEqual(self.client.post("/api/goals", headers=self.owner_headers, json={
            "name": "Emergency fund", "target": 100,
        }).status_code, 200)
        goal_id = self.client.get("/api/goals", headers=self.owner_headers).json[0]["id"]
        invite = self.client.post("/api/invite", headers=self.owner_headers,
                                  json={"email": "saver@example.com"}).json["invitation"]
        signup = self.client.post("/api/signup", json={
            "name": "Saver", "email": "saver@example.com", "password": "password123",
            "invite_token": invite["link"].split("invite=", 1)[1],
        })
        member_headers = {"Authorization": f"Bearer {signup.json['token']}"}
        added = self.client.post(f"/api/goals/{goal_id}/add", headers=member_headers,
                                 json={"amount": 60, "note": "Payday"})
        self.assertEqual(added.status_code, 200)
        detail = self.client.get(f"/api/goals/{goal_id}", headers=member_headers).json
        self.assertEqual(detail["saved"], 60)
        self.assertEqual(detail["remaining"], 40)
        self.assertEqual(detail["contributions"][0]["member"], "Saver")
        self.assertEqual(detail["contributions"][0]["note"], "Payday")
        self.assertEqual(self.client.post(f"/api/goals/{goal_id}/add", headers=member_headers,
            json={"amount": 50}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/goals/{goal_id}/add", headers=member_headers,
            json={"amount": 40}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/goals/{goal_id}/add", headers=member_headers,
            json={"amount": 1}).status_code, 409)
        summary = self.client.get("/api/goals", headers=self.owner_headers).json[0]
        self.assertEqual(summary["contributions"], 2)
        self.assertEqual(summary["remaining"], 0)

    def test_invalid_money_dates_and_repeat_bill_payment_are_rejected(self):
        bad_amount = self.client.post("/api/transactions", headers=self.owner_headers,
                                      json={"amount": "NaN", "kind": "expense"})
        self.assertEqual(bad_amount.status_code, 400)
        bad_date = self.client.post("/api/transactions", headers=self.owner_headers,
                                    json={"amount": 10, "kind": "transfer", "date": "not-a-date"})
        self.assertEqual(bad_date.status_code, 400)
        self.client.post("/api/bills", headers=self.owner_headers, json={"name": "Power", "amount": 10})
        with gastos.app.app_context():
            bill_id = gastos.Bill.query.first().id
        edited = self.client.put(f"/api/bills/{bill_id}", headers=self.owner_headers,
                                 json={"name": "Power bill", "amount": 12, "due": date.today().isoformat()})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(self.client.post(f"/api/bills/{bill_id}/pay", headers=self.owner_headers).status_code, 200)
        self.assertEqual(self.client.post(f"/api/bills/{bill_id}/pay", headers=self.owner_headers).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/bills/{bill_id}", headers=self.owner_headers).status_code, 409)
        self.client.post("/api/bills", headers=self.owner_headers, json={"name": "Water", "amount": 9})
        with gastos.app.app_context():
            water_id = gastos.Bill.query.filter_by(name="Water").one().id
        self.assertEqual(self.client.delete(f"/api/bills/{water_id}", headers=self.owner_headers).status_code, 200)

    def test_paymongo_checkout_is_mocked_and_does_not_grant_premium(self):
        plan = {"data": {"attributes": {"currency": "PHP", "amount": 9900,
                                           "interval": "monthly", "interval_count": 1}}}
        customer = {"data": {"id": "cus_test_1"}}
        created = {"data": {"id": "sub_test_1", "attributes": {
            "status": "incomplete", "latest_invoice": {"payment_intent": {"id": "pi_test_1"}}
        }}}
        intent = {"data": {"attributes": {"client_key": "pi_test_1_client"}}}

        def fake_request(method, path, payload=None, idempotency_key=None):
            if method == "GET" and path.startswith("/subscriptions/plans/"):
                return plan
            if method == "POST" and path == "/customers":
                return customer
            if method == "POST" and path == "/subscriptions":
                return created
            if method == "GET" and path == "/payment_intents/pi_test_1":
                return intent
            self.fail(f"Unexpected PayMongo request: {method} {path}")

        with patch.dict(os.environ, {
            "PAYMENT_PROVIDER": "paymongo", "PAYMENT_PROVIDER_SECRET": "sk_test_mock",
            "PAYMENT_PUBLIC_KEY": "pk_test_mock", "PAYMONGO_PLAN_MONTHLY_ID": "plan_test_monthly",
        }, clear=False), patch("app.paymongo_request", side_effect=fake_request):
            response = self.client.post("/api/subscriptions/checkout", headers=self.owner_headers,
                                        json={"period": "monthly", "payment_method": "card"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["payment_intent_id"], "pi_test_1")
        self.assertEqual(response.json["amount"], 99)
        self.assertTrue(response.json["return_url"].startswith("https://gastos.example.test/"))
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "free")

    def test_paymongo_webhook_requires_valid_signature_and_deduplicates_events(self):
        with gastos.app.app_context():
            family_id = gastos.Family.query.one().id
            subscription = gastos.Subscription(family_id=family_id, plan="premium", period="monthly",
                                               amount=99, status="incomplete", provider_reference="sub_test_webhook")
            gastos.db.session.add(subscription)
            gastos.db.session.commit()

        envelope = {"data": {"id": "evt_test_1", "attributes": {
            "type": "subscription.activated", "livemode": False,
            "data": {"id": "sub_test_webhook", "attributes": {"status": "active"}},
        }}}
        raw = __import__("json").dumps(envelope, separators=(",", ":")).encode()
        timestamp = str(int(__import__("time").time()))
        digest = gastos.hmac.new(b"whsec_test_mock", timestamp.encode() + b"." + raw,
                                 gastos.hashlib.sha256).hexdigest()
        headers = {"Paymongo-Signature": f"t={timestamp},te={digest}"}
        with patch.dict(os.environ, {
            "PAYMENT_PROVIDER_SECRET": "sk_test_mock", "PAYMONGO_WEBHOOK_SECRET": "whsec_test_mock",
        }, clear=False):
            self.assertEqual(self.client.post("/webhooks/paymongo", data=raw,
                                               headers={"Paymongo-Signature": f"t={timestamp},te=bad"}).status_code, 401)
            first = self.client.post("/webhooks/paymongo", data=raw, headers=headers)
            second = self.client.post("/webhooks/paymongo", data=raw, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.json.get("duplicate"), True)
        self.assertEqual(self.client.get("/api/me", headers=self.owner_headers).json["family"]["plan"], "premium")

    def test_paid_recurring_invoice_extends_live_subscription_from_prior_expiry(self):
        today = gastos.app_today()
        old_expiry = today + timedelta(days=10)
        with gastos.app.app_context():
            family_id = gastos.Family.query.one().id
            subscription = gastos.Subscription(family_id=family_id, plan="premium", period="monthly",
                amount=99, status="active", payment_mode="live", payment_method="card",
                provider_reference="sub_test_renewal", start_date=today, expires_at=old_expiry)
            gastos.db.session.add(subscription)
            gastos.db.session.commit()

        envelope = {"data": {"id": "evt_test_invoice_paid", "attributes": {
            "type": "subscription.invoice.paid", "livemode": False,
            "data": {"id": "in_test_1", "attributes": {
                "resource_id": "sub_test_renewal", "amount": 9900, "currency": "PHP",
            }},
        }}}
        raw = __import__("json").dumps(envelope, separators=(",", ":")).encode()
        timestamp = str(int(__import__("time").time()))
        digest = gastos.hmac.new(b"whsec_test_mock", timestamp.encode() + b"." + raw,
                                 gastos.hashlib.sha256).hexdigest()
        with patch.dict(os.environ, {
            "PAYMENT_PROVIDER_SECRET": "sk_test_mock", "PAYMONGO_WEBHOOK_SECRET": "whsec_test_mock",
            "PAYMENT_MODE": "live",
        }, clear=False):
            result = self.client.post("/webhooks/paymongo", data=raw,
                headers={"Paymongo-Signature": f"t={timestamp},te={digest}"})
        self.assertEqual(result.status_code, 200)
        with gastos.app.app_context():
            subscription = gastos.Subscription.query.filter_by(provider_reference="sub_test_renewal").one()
            self.assertEqual(subscription.expires_at, gastos.add_subscription_period(old_expiry, "monthly"))
            payment = gastos.SubscriptionPayment.query.filter_by(subscription_id=subscription.id).one()
            self.assertEqual((payment.amount, payment.status), (99, "succeeded"))

    def test_checkout_mode_is_server_configuration_not_old_subscription_mode(self):
        with patch.dict(os.environ, {"PAYMENT_MODE": "live", "DEMO_PAYMENTS": ""}, clear=False):
            with gastos.app.app_context():
                family = gastos.Family.query.one()
                sub = gastos.Subscription(family_id=family.id, plan="premium", period="monthly", amount=99,
                    status="expired", payment_mode="demo", start_date=gastos.app_today() - timedelta(days=60),
                    expires_at=gastos.app_today() - timedelta(days=30))
                gastos.db.session.add(sub)
                gastos.db.session.commit()
            status = self.client.get("/api/subscriptions/status", headers=self.owner_headers)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json["configured_mode"], "live")
        self.assertEqual(status.json["payment_mode"], "demo")

    def test_owner_can_remove_member_without_deleting_account_or_history(self):
        invite = self.client.post("/api/invite", headers=self.owner_headers,
                                  json={"email": "remove-me@example.com"}).json["invitation"]
        signed = invite["link"].split("invite=", 1)[1]
        signup = self.client.post("/api/signup", json={"name": "Member", "email": "remove-me@example.com",
                                                        "password": "password123", "invite_token": signed})
        member_headers = {"Authorization": f"Bearer {signup.json['token']}"}
        self.client.post("/api/transactions", headers=member_headers,
                         json={"kind": "expense", "amount": 75, "category": "Food", "note": "History"})
        with gastos.app.app_context():
            member = gastos.User.query.filter_by(email="remove-me@example.com").one()
            member_id = member.id
        self.assertEqual(self.client.delete(f"/api/family/members/{member_id}", headers=member_headers).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/family/members/{member_id}", headers=self.owner_headers).status_code, 200)
        self.assertIsNone(self.client.get("/api/me", headers=member_headers).json["family"])
        with gastos.app.app_context():
            self.assertEqual(gastos.Tx.query.filter_by(note="History").count(), 1)

    def test_bill_status_uses_philippine_local_date(self):
        today = gastos.app_today()
        for label, due in (("Today bill", today), ("Old bill", today - timedelta(days=1))):
            self.client.post("/api/bills", headers=self.owner_headers,
                             json={"name": label, "amount": 100, "due": due.isoformat()})
        bills = {row["name"]: row for row in self.client.get("/api/bills", headers=self.owner_headers).json}
        self.assertEqual(bills["Today bill"]["due_status"], "due_today")
        self.assertEqual(bills["Old bill"]["due_status"], "overdue")


    def test_wallets_belong_to_each_account_and_track_balances(self):
        def post(path, body, headers=None):
            return self.client.post(path, headers=headers or self.owner_headers, json=body)

        cash = post("/api/wallets", {"kind": "cash", "name": "Cash on hand", "opening_balance": 1000}).json["id"]
        debit = post("/api/wallets", {"kind": "card", "card_type": "debit", "name": "Payroll", "bank": "BDO",
                                      "last4": "4821", "opening_balance": 5000}).json["id"]
        credit = post("/api/wallets", {"kind": "card", "card_type": "credit", "name": "Shopping", "bank": "BPI",
                                       "last4": "1188", "credit_limit": 30000, "opening_balance": 2000}).json["id"]
        # Only the last 4 digits are accepted; bad input is rejected.
        for bad in ({"last4": "4111111111111111"}, {"last4": "12a4"}, {"last4": ""}, {"card_type": "prepaid"}):
            body = {"kind": "card", "card_type": "debit", "name": "Bad", "last4": "1234", **bad}
            self.assertEqual(post("/api/wallets", body).status_code, 400, bad)
        self.assertEqual(post("/api/wallets", {"kind": "cash", "name": "", "opening_balance": 0}).status_code, 400)
        self.assertEqual(post("/api/wallets", {"kind": "cash", "name": "X", "opening_balance": -5}).status_code, 400)
        self.assertEqual(post("/api/wallets", {"kind": "crypto", "name": "X"}).status_code, 400)

        today = date.today().isoformat()
        for wallet_id, kind, amount in ((cash, "expense", 250), (cash, "income", 100), (debit, "expense", 1200),
                                        (credit, "expense", 500), (credit, "income", 300)):
            self.assertEqual(post("/api/transactions", {"kind": kind, "amount": amount, "category": "Other",
                                                        "date": today, "wallet_id": wallet_id}).status_code, 200)
        listing = self.client.get("/api/wallets", headers=self.owner_headers).json
        balances = {w["id"]: w for w in listing["wallets"]}
        self.assertEqual(balances[cash]["balance"], 850)
        self.assertEqual(balances[debit]["balance"], 3800)
        self.assertEqual(balances[credit]["owed"], 2200)          # 2000 owed + 500 spent - 300 paid
        self.assertEqual(balances[credit]["available"], 27800)
        self.assertEqual(listing["totals"], {"cash": 850, "bank": 0, "ewallet": 0,
                                              "debit": 3800, "available": 4650, "owed": 2200})
        self.assertEqual([w["kind"] for w in listing["wallets"]], ["cash", "card", "card"])

        # Adjust sets the balance (or the amount owed) without adding a transaction.
        self.assertEqual(post(f"/api/wallets/{cash}/adjust", {"amount": 1000, "reason": "Cash count", "date": today}).status_code, 200)
        self.assertEqual(post(f"/api/wallets/{credit}/adjust", {"amount": 0, "reason": "Statement reconciliation", "date": today}).status_code, 200)
        balances = {w["id"]: w for w in self.client.get("/api/wallets", headers=self.owner_headers).json["wallets"]}
        self.assertEqual(balances[cash]["balance"], 1000)
        self.assertEqual(balances[credit]["owed"], 0)
        self.assertEqual(len(self.client.get("/api/transactions", headers=self.owner_headers).json), 5)

        # Wallet detail shows its own transactions; edit keeps the card type and never changes the balance.
        detail = self.client.get(f"/api/wallets/{debit}", headers=self.owner_headers).json
        self.assertEqual([t["wallet"] for t in detail["transactions"]], ["Payroll"])
        edited = self.client.put(f"/api/wallets/{debit}", headers=self.owner_headers,
                                 json={"name": "Payroll card", "bank": "BDO", "last4": "9999", "card_type": "credit"})
        self.assertEqual(edited.status_code, 200)
        detail = self.client.get(f"/api/wallets/{debit}", headers=self.owner_headers).json
        self.assertEqual((detail["name"], detail["last4"], detail["card_type"], detail["balance"]),
                         ("Payroll card", "9999", "debit", 3800))

        # A transaction can only use a wallet that exists and belongs to the person logging it.
        self.assertEqual(post("/api/transactions", {"kind": "expense", "amount": 5, "category": "Food",
                                                    "wallet_id": 99999}).status_code, 400)

        # A family member has their own wallets: they cannot see, use or change the owner's, and any
        # member can manage their own without being a Parent.
        invite = self.client.post("/api/invite", headers=self.owner_headers, json={"email": "wallet-member@example.com"}).json["invitation"]
        token = invite["link"].split("invite=", 1)[1]
        signup = self.client.post("/api/signup", json={"name": "Wallet Member", "email": "wallet-member@example.com",
                                                       "password": "password123", "invite_token": token})
        member = {"Authorization": f"Bearer {signup.json['token']}"}
        self.assertEqual(self.client.get("/api/wallets", headers=member).json["wallets"], [])
        self.assertEqual(self.client.get(f"/api/wallets/{cash}", headers=member).status_code, 404)
        self.assertEqual(self.client.put(f"/api/wallets/{cash}", headers=member, json={"name": "Mine"}).status_code, 404)
        self.assertEqual(post(f"/api/wallets/{cash}/adjust", {"amount": 1}, member).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/wallets/{cash}", headers=member).status_code, 404)
        self.assertEqual(post("/api/transactions", {"kind": "expense", "amount": 10, "category": "Food",
                                                    "wallet_id": cash}, member).status_code, 400)
        mine = post("/api/wallets", {"kind": "cash", "name": "Allowance", "opening_balance": 200}, member)
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(post("/api/transactions", {"kind": "expense", "amount": 50, "category": "Food",
                                                    "date": today, "wallet_id": mine.json["id"]}, member).status_code, 200)
        member_wallets = self.client.get("/api/wallets", headers=member).json
        self.assertEqual([(w["name"], w["balance"]) for w in member_wallets["wallets"]], [("Allowance", 150)])
        # The owner's balances are unaffected, and the owner never sees the member's wallet name or id.
        owner_wallets = self.client.get("/api/wallets", headers=self.owner_headers).json["wallets"]
        self.assertEqual(sorted(w["name"] for w in owner_wallets), ["Cash on hand", "Payroll card", "Shopping"])
        member_tx = [t for t in self.client.get("/api/transactions", headers=self.owner_headers).json if t["amount"] == 50][0]
        self.assertEqual((member_tx["wallet"], member_tx["wallet_id"], member_tx["mine"]), (None, None, False))
        # Even an owner editing the member's transaction cannot attach the owner's wallet to it.
        self.assertEqual(self.client.put(f"/api/transactions/{member_tx['id']}", headers=self.owner_headers,
                                         json={"kind": "expense", "amount": 50, "category": "Food", "date": today,
                                               "wallet_id": cash}).status_code, 400)

        # Another family's account sees nothing of this one.
        other = self.client.post("/api/signup", json={"name": "Other", "email": "other-wallets@example.com", "password": "password123"})
        other_headers = {"Authorization": f"Bearer {other.json['token']}"}
        self.client.post("/api/family", headers=other_headers, json={"name": "Other Family"})
        self.assertEqual(self.client.get(f"/api/wallets/{cash}", headers=other_headers).status_code, 404)
        self.assertEqual(self.client.get("/api/wallets", headers=other_headers).json["wallets"], [])

        # Dashboard summary is per account, then deleting a wallet keeps its transactions but unlinks them.
        dash = self.client.get("/api/dashboard", headers=self.owner_headers).json
        self.assertEqual(dash["wallet_count"], 3)
        self.assertEqual(dash["wallet_totals"]["available"], dash["wallet_totals"]["cash"] + dash["wallet_totals"]["debit"])
        self.assertEqual(self.client.get("/api/dashboard", headers=member).json["wallet_count"], 1)
        self.assertEqual(self.client.delete(f"/api/wallets/{debit}", headers=self.owner_headers).status_code, 200)
        self.assertNotIn(debit, [w["id"] for w in self.client.get("/api/wallets", headers=self.owner_headers).json["wallets"]])
        rows = self.client.get("/api/transactions", headers=self.owner_headers).json
        self.assertEqual(len(rows), 6)
        with gastos.app.app_context():
            archived = gastos.db.session.get(gastos.Wallet, debit)
            linked = gastos.Tx.query.filter_by(wallet_id=debit).one()
            self.assertTrue(archived.archived)
            self.assertEqual(linked.amount, 1200)

    def test_bank_and_ewallet_opening_balances_are_not_income(self):
        bank = self.client.post("/api/wallets", headers=self.owner_headers, json={
            "kind": "bank", "name": "BDO Savings", "bank": "BDO", "opening_balance": 20000,
        })
        ewallet = self.client.post("/api/wallets", headers=self.owner_headers, json={
            "kind": "ewallet", "name": "Daily GCash", "bank": "GCash", "opening_balance": 1500,
        })
        self.assertEqual((bank.status_code, ewallet.status_code), (200, 200))
        overview = self.client.get("/api/wallets", headers=self.owner_headers).json
        by_type = {w["kind"]: w for w in overview["wallets"]}
        self.assertEqual(by_type["bank"]["balance"], 20000)
        self.assertEqual(by_type["ewallet"]["balance"], 1500)
        self.assertEqual(overview["totals"]["available"], 21500)
        self.assertEqual(self.client.get("/api/dashboard", headers=self.owner_headers).json["income"], 0)

    def test_dashboard_and_wallet_month_sums_use_integer_user_and_bounded_date_filters(self):
        today = gastos.app_today()
        month_start = today.replace(day=1)
        next_month = (month_start + timedelta(days=32)).replace(day=1)
        previous_month = month_start - timedelta(days=1)
        wallet_id = self.client.post("/api/wallets", headers=self.owner_headers, json={
            "kind": "cash", "name": "Cash", "opening_balance": 100,
        }).json["id"]
        owner_id = self.client.get("/api/me", headers=self.owner_headers).json["id"]
        with gastos.app.app_context():
            owner = gastos.db.session.get(gastos.User, owner_id)
            gastos.db.session.add_all([
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="income", amount=40,
                          category="Other", date=previous_month, status="approved", wallet_id=wallet_id),
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="income", amount=100,
                          category="Salary", date=month_start, status="approved", wallet_id=wallet_id),
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="expense", amount=30,
                          category="Food", date=today, status="approved", wallet_id=wallet_id),
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="expense", amount=70,
                          category="Food", date=next_month, status="approved", wallet_id=wallet_id),
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="income", amount=500,
                          category="Other", date=today, status="pending", wallet_id=wallet_id),
                gastos.Tx(family_id=owner.family_id, user_id=owner_id, kind="expense", amount=900,
                          category="Food", date=today, status="rejected", wallet_id=wallet_id),
            ])
            gastos.db.session.commit()

        dashboard = self.client.get(
            f"/api/dashboard?month={today.month}&year={today.year}", headers=self.owner_headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.json)
        self.assertEqual((dashboard.json["income"], dashboard.json["expense"]), (100, 30))
        self.assertEqual(dashboard.json["wallet_totals"]["available"], 140)

        overview = self.client.get("/api/wallets", headers=self.owner_headers)
        self.assertEqual(overview.status_code, 200, overview.json)
        wallet = next(row for row in overview.json["wallets"] if row["id"] == wallet_id)
        self.assertEqual((wallet["month_income"], wallet["month_expense"]), (100, 30))

        # The same integer-user/date-bound query shape must compile with PostgreSQL's dialect.
        with gastos.app.app_context():
            query = gastos.db.session.query(gastos.Tx.wallet_id).filter(
                gastos.Tx.user_id == owner_id,
                gastos.Tx.status == "approved",
                gastos.Tx.date >= month_start,
                gastos.Tx.date < next_month,
            )
            compiled = query.statement.compile(dialect=postgresql.dialect())
        params = list(compiled.params.values())
        self.assertIn(owner_id, params)
        self.assertIn(month_start, params)
        self.assertIn(next_month, params)

    def test_existing_funds_wallet_adds_to_balance_but_not_income_and_expenses_reconcile(self):
        today=gastos.app_today()
        wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"cash","name":"Cash","opening_balance":6000,"funding_source":"existing"})
        wid=wallet.json["id"]
        self.assertEqual(self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"expense","amount":200,"category":"Food","date":today.isoformat(),"wallet_id":wid}).status_code,200)
        dash=self.client.get(f"/api/dashboard?month={today.month}&year={today.year}",headers=self.owner_headers).json
        self.assertEqual((dash["income"],dash["expense"],dash["balance"]),(0,200,-200))
        self.assertEqual(dash["wallet_totals"]["available"],5800)
        self.assertEqual((dash["wallet_period"]["beginning_balance"],dash["wallet_period"]["existing_funds_added"],
                          dash["wallet_period"]["ending_balance"]),(0,6000,5800))

    def test_new_income_initial_wallet_funding_creates_one_income_and_balances_once(self):
        today=gastos.app_today()
        wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"bank","name":"Payroll","bank":"BDO","opening_balance":6000,
            "funding_source":"income","income_category":"Salary","income_source":"Acme payroll",
            "income_date":today.isoformat(),"income_note":"December salary"})
        self.assertEqual(wallet.status_code,200,wallet.json)
        wid=wallet.json["id"]
        rows=self.client.get("/api/transactions",headers=self.owner_headers).json
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["kind"],rows[0]["amount"],rows[0]["wallet_id"]),("income",6000,wid))
        self.assertIn("Acme payroll",rows[0]["note"])
        self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"expense","amount":200,"category":"Food","date":today.isoformat(),"wallet_id":wid})
        dash=self.client.get(f"/api/dashboard?month={today.month}&year={today.year}",headers=self.owner_headers).json
        self.assertEqual((dash["income"],dash["expense"],dash["balance"]),(6000,200,5800))
        self.assertEqual((dash["wallet_totals"]["available"],dash["wallet_period"]["ending_balance"]),(5800,5800))
        missing_wallet=self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"income","amount":50,"category":"Gift","date":today.isoformat()})
        self.assertEqual(missing_wallet.status_code,400)

    def test_income_can_create_destination_wallet_atomically_without_duplicate_amount(self):
        today=gastos.app_today()
        response=self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"income","amount":2000,"category":"Business","source":"Weekend orders",
            "date":today.isoformat(),"wallet_id":"new","new_wallet_kind":"ewallet",
            "new_wallet_name":"Maya","new_wallet_bank":"Maya"})
        self.assertEqual(response.status_code,200,response.json)
        wallets=self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]
        rows=self.client.get("/api/transactions",headers=self.owner_headers).json
        self.assertEqual((len(wallets),len(rows),wallets[0]["balance"]),(1,1,2000))
        self.assertEqual(rows[0]["amount"],2000)

    def test_creating_wallet_from_another_wallet_is_a_transfer_not_income(self):
        today=gastos.app_today()
        source=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"bank","name":"Savings","opening_balance":1000}).json["id"]
        target=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"cash","name":"Spending cash","opening_balance":1000,"funding_source":"transfer",
            "from_wallet_id":source,"transfer_date":today.isoformat()})
        self.assertEqual(target.status_code,200,target.json)
        rows={w["name"]:w["balance"] for w in self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]}
        self.assertEqual(rows,{"Savings":0,"Spending cash":1000})
        dash=self.client.get(f"/api/dashboard?month={today.month}&year={today.year}",headers=self.owner_headers).json
        self.assertEqual((dash["income"],dash["expense"],dash["wallet_totals"]["available"]),(0,0,1000))

    def test_reclassifying_opening_funds_preserves_balance_and_audits_reversal(self):
        today=gastos.app_today()
        wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"cash","name":"Cash","opening_balance":6000}).json["id"]
        self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"expense","amount":200,"category":"Food","date":today.isoformat(),"wallet_id":wallet})
        before=self.client.get("/api/wallets",headers=self.owner_headers).json["totals"]["available"]
        corrected=self.client.post(f"/api/wallets/{wallet}/reclassify-opening",headers=self.owner_headers,json={
            "amount":6000,"category":"Salary","source":"December salary","date":today.isoformat()})
        self.assertEqual(corrected.status_code,200,corrected.json)
        self.assertEqual(self.client.get("/api/wallets",headers=self.owner_headers).json["totals"]["available"],before)
        tx_id=corrected.json["transaction_id"]
        edited=self.client.put(f"/api/transactions/{tx_id}",headers=self.owner_headers,json={
            "kind":"income","amount":5000,"category":"Salary","source":"December salary",
            "note":"Corrected amount","date":today.isoformat(),"wallet_id":wallet})
        self.assertEqual(edited.status_code,200,edited.json)
        with gastos.app.app_context():
            self.assertEqual(gastos.db.session.get(gastos.Wallet,wallet).opening_balance,1000)
        self.assertEqual(self.client.get("/api/wallets",headers=self.owner_headers).json["totals"]["available"],before)
        self.assertEqual(self.client.delete(f"/api/transactions/{tx_id}",headers=self.owner_headers).status_code,200)
        with gastos.app.app_context():
            self.assertEqual(gastos.db.session.get(gastos.Wallet,wallet).opening_balance,6000)
            audit=gastos.WalletReclassification.query.filter_by(transaction_id=tx_id).one()
            self.assertEqual(audit.status,"voided")
        self.assertEqual(self.client.get("/api/wallets",headers=self.owner_headers).json["totals"]["available"],before)

    def test_dashboard_custom_date_range_changes_flow_but_not_current_wallet_total(self):
        today=gastos.app_today();wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={
            "kind":"cash","name":"Cash","opening_balance":1000}).json["id"]
        self.client.post("/api/transactions",headers=self.owner_headers,json={
            "kind":"income","amount":300,"category":"Gift","source":"Birthday","wallet_id":wallet,
            "date":today.isoformat()})
        current=self.client.get(f"/api/dashboard?period=custom&start={today.isoformat()}&end={today.isoformat()}",headers=self.owner_headers).json
        empty=self.client.get(f"/api/dashboard?period=custom&start={(today-timedelta(days=2)).isoformat()}&end={(today-timedelta(days=1)).isoformat()}",headers=self.owner_headers).json
        self.assertEqual((current["income"],current["wallet_totals"]["available"]),(300,1300))
        self.assertEqual((empty["income"],empty["wallet_totals"]["available"]),(0,1300))

    def test_wallet_transfers_are_atomic_idempotent_and_not_income(self):
        def post(path, body):
            return self.client.post(path, headers=self.owner_headers, json=body)
        source = post("/api/wallets", {"kind":"bank","name":"Savings","bank":"BDO","opening_balance":1000}).json["id"]
        target = post("/api/wallets", {"kind":"cash","name":"Cash","opening_balance":0}).json["id"]
        payload = {"from_wallet_id":source,"to_wallet_id":target,"amount":300,"fee":5,
                   "date":date.today().isoformat(),"request_key":"test-transfer-1"}
        self.assertEqual(post("/api/wallet-transfers",payload).status_code,200)
        self.assertEqual(post("/api/wallet-transfers",payload).json["duplicate"],1)
        self.assertEqual(post("/api/wallet-transfers",{**payload,"request_key":"same-wallet","to_wallet_id":source}).status_code,400)
        rows=self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]
        balances={w["id"]:w["balance"] for w in rows}
        self.assertEqual((balances[source],balances[target]),(695,300))
        dash=self.client.get("/api/dashboard",headers=self.owner_headers).json
        self.assertEqual(dash["income"],0)
        self.assertEqual(dash["expense"],5)

    def test_currency_is_persisted_as_integer_centavos_and_rounds_half_up(self):
        wallet=self.client.post("/api/wallets",headers=self.owner_headers,json={"kind":"cash","name":"Centavo test","opening_balance":"10.105"})
        self.assertEqual(wallet.status_code,200)
        wallet_id=wallet.json["id"]
        with gastos.app.app_context():
            stored=gastos.db.session.execute(gastos.db.text("SELECT opening_balance FROM wallet WHERE id=:id"),{"id":wallet_id}).scalar()
        self.assertEqual(int(stored),1011)
        self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"income","amount":"0.10","category":"Other","wallet_id":wallet_id})
        self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"income","amount":"0.20","category":"Other","wallet_id":wallet_id})
        wallets=self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]
        balance=next(w["balance"] for w in wallets if w["id"]==wallet_id)
        self.assertEqual(balance,10.41)

    def test_weekly_funded_allowance_pays_once_per_period(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"weekly-allowance@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Weekly Member","email":"weekly-allowance@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member={"Authorization":f"Bearer {signup.json['token']}"}
        member_id=self.client.get("/api/me",headers=member).json["id"]
        source=self.client.post("/api/wallets",headers=self.owner_headers,json={"kind":"cash","name":"Parent cash","opening_balance":1000}).json["id"]
        target=self.client.post("/api/wallets",headers=member,json={"kind":"cash","name":"Weekly allowance","opening_balance":0}).json["id"]
        req=self.client.post("/api/family/allowance-requests",headers=member,json={"type":"funded","amount":100,"reason":"Weekly allowance","target_wallet_id":target}).json
        self.client.post(f"/api/family/allowance-requests/{req['id']}/decision",headers=self.owner_headers,json={"decision":"approve","from_wallet_id":source})
        today=date.today()
        created=self.client.post("/api/family/allocations",headers=self.owner_headers,json={"kind":"funded_allowance","request_id":req["id"],"name":"Weekly allowance","amount":100,"frequency":"weekly","start_date":today.isoformat(),"source_wallet_id":source})
        self.assertEqual(created.status_code,200)
        duplicate=self.client.post("/api/family/allocations",headers=self.owner_headers,json={"kind":"funded_allowance","request_id":req["id"],"name":"Weekly allowance","amount":100,"frequency":"weekly","start_date":today.isoformat(),"source_wallet_id":source})
        self.assertEqual((duplicate.status_code,duplicate.json.get("duplicate")),(200,1))
        def balances():
            own=self.client.get("/api/wallets",headers=self.owner_headers).json["wallets"]
            child=self.client.get("/api/wallets",headers=member).json["wallets"]
            return next(w["balance"] for w in own if w["id"]==source),next(w["balance"] for w in child if w["id"]==target)
        self.assertEqual(balances(),(900,100))
        self.client.get("/api/family/allocations?member_id="+str(member_id),headers=self.owner_headers)
        self.assertEqual(balances(),(900,100))
        with patch.object(gastos,"app_today",return_value=today+timedelta(days=7)):
            self.client.get("/api/family/allocations?member_id="+str(member_id),headers=self.owner_headers)
            self.assertEqual(balances(),(800,200))
            self.client.get("/api/family/allocations?member_id="+str(member_id),headers=self.owner_headers)
            self.assertEqual(balances(),(800,200))
            history=self.client.get(f"/api/family/allocations/{created.json['id']}/history",headers=member)
            self.assertEqual(len(history.json),2)
            self.assertTrue(all(x["status"]=="paid" for x in history.json))

    def test_unused_member_budget_rolls_over_with_dated_period_history(self):
        invite=self.client.post("/api/invite",headers=self.owner_headers,json={"email":"carryover@example.com"}).json["invitation"]
        signup=self.client.post("/api/signup",json={"name":"Carry Member","email":"carryover@example.com","password":"password123","invite_token":invite["link"].split("invite=",1)[1]})
        member={"Authorization":f"Bearer {signup.json['token']}"}
        member_id=self.client.get("/api/me",headers=member).json["id"]
        today=date.today()
        self.client.post("/api/family/allocations",headers=self.owner_headers,json={"member_id":member_id,"kind":"budget","name":"Weekly cap","amount":100,"frequency":"weekly","start_date":(today-timedelta(days=7)).isoformat(),"carryover":True})
        self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"expense","amount":30,"category":"Food","responsible_id":member_id,"date":(today-timedelta(days=1)).isoformat()})
        self.client.post("/api/transactions",headers=self.owner_headers,json={"kind":"expense","amount":50,"category":"Food","responsible_id":member_id,"date":today.isoformat()})
        current=self.client.get(f"/api/family/allocations?member_id={member_id}",headers=member).json[0]
        self.assertEqual((current["amount"],current["spent"],current["remaining"],current["carryover"]),(170,50,120,True))
        history=self.client.get(f"/api/family/allocations/{current['id']}/history",headers=member).json
        self.assertEqual(len(history),2)
        closed=next(p for p in history if p["period_end"]<today.isoformat())
        self.assertEqual((closed["allocated"],closed["spent"],closed["carryover_in"],closed["remaining"]),(100,30,0,70))

    def test_cash_and_debit_wallets_cannot_be_overdrawn_but_credit_cards_can(self):
        def post(path, body):
            return self.client.post(path, headers=self.owner_headers, json=body)

        cash = post("/api/wallets", {"kind": "cash", "name": "Cash", "opening_balance": 100}).json["id"]
        credit = post("/api/wallets", {"kind": "card", "card_type": "credit", "name": "Card", "last4": "1111",
                                       "opening_balance": 0}).json["id"]
        spend = {"kind": "expense", "category": "Food", "date": date.today().isoformat()}
        self.assertEqual(post("/api/transactions", {**spend, "amount": 150, "wallet_id": cash}).status_code, 400)
        self.assertEqual(post("/api/transactions", {**spend, "amount": 100, "wallet_id": cash}).status_code, 200)
        self.assertEqual(post("/api/transactions", {**spend, "amount": 5000, "wallet_id": credit}).status_code, 200)
        self.assertEqual(post("/api/transactions", {**spend, "amount": 5000}).status_code, 200)
        tx = [t for t in self.client.get("/api/transactions", headers=self.owner_headers).json if t["wallet_id"] == cash][0]
        edit = self.client.put(f"/api/transactions/{tx['id']}", headers=self.owner_headers,
                               json={**spend, "amount": 90, "wallet_id": cash})
        self.assertEqual(edit.status_code, 200)
        edit = self.client.put(f"/api/transactions/{tx['id']}", headers=self.owner_headers,
                               json={**spend, "amount": 120, "wallet_id": cash})
        self.assertEqual(edit.status_code, 400)

    def test_paying_a_bill_can_use_a_wallet(self):
        cash = self.client.post("/api/wallets", headers=self.owner_headers,
                                json={"kind": "cash", "name": "Cash", "opening_balance": 500}).json["id"]
        for name, amount in (("Power", 300), ("Rent", 9000)):
            self.client.post("/api/bills", headers=self.owner_headers, json={"name": name, "amount": amount})
        bills = {b["name"]: b["id"] for b in self.client.get("/api/bills", headers=self.owner_headers).json}
        self.assertEqual(self.client.post(f"/api/bills/{bills['Rent']}/pay", headers=self.owner_headers,
                                          json={"wallet_id": cash}).status_code, 400)
        self.assertEqual(self.client.post(f"/api/bills/{bills['Power']}/pay", headers=self.owner_headers,
                                          json={"wallet_id": cash}).status_code, 200)
        balance = self.client.get("/api/wallets", headers=self.owner_headers).json["wallets"][0]["balance"]
        self.assertEqual(balance, 200)
        self.assertEqual(self.client.post(f"/api/bills/{bills['Rent']}/pay", headers=self.owner_headers).status_code, 200)

    def test_goals_can_be_edited_and_deleted_by_managers(self):
        self.client.post("/api/goals", headers=self.owner_headers, json={"name": "Trip", "target": 1000})
        goal_id = self.client.get("/api/goals", headers=self.owner_headers).json[0]["id"]
        self.client.post(f"/api/goals/{goal_id}/add", headers=self.owner_headers, json={"amount": 400})
        over = self.client.post(f"/api/goals/{goal_id}/add", headers=self.owner_headers, json={"amount": 5000})
        self.assertIn("₱600.00", over.json["error"])
        self.assertEqual(self.client.put(f"/api/goals/{goal_id}", headers=self.owner_headers,
                                         json={"name": "Trip", "target": 300}).status_code, 400)
        self.assertEqual(self.client.put(f"/api/goals/{goal_id}", headers=self.owner_headers,
                                         json={"name": "Beach trip", "target": 2000}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/goals/{goal_id}", headers=self.owner_headers).json["name"], "Beach trip")
        self.assertEqual(self.client.delete(f"/api/goals/{goal_id}", headers=self.owner_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/goals", headers=self.owner_headers).json, [])

    def test_unknown_api_routes_return_json_and_responses_carry_security_headers(self):
        missing = self.client.get("/api/does-not-exist", headers=self.owner_headers)
        self.assertEqual(missing.status_code, 404)
        self.assertIn("error", missing.json)
        self.assertEqual(missing.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(missing.headers["X-Frame-Options"], "DENY")

class RuntimeConfigTests(unittest.TestCase):
    base_env = {
        "APP_ENV": "production",
        "SECRET_KEY": "production-secret-key-" + "x" * 32,
        "DATABASE_URL": "postgresql://user:password@db.example.test/gastos",
        "APP_BASE_URL": "https://gastos.example.test",
    }

    def config(self, **overrides):
        env = dict(self.base_env)
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        with patch.dict(os.environ, env, clear=True):
            return gastos.runtime_config()

    def test_runtime_config_requires_explicit_environment(self):
        with self.assertRaisesRegex(RuntimeError, "APP_ENV must be explicitly set"):
            self.config(APP_ENV=None)
        with self.assertRaisesRegex(RuntimeError, "APP_ENV must be explicitly set"):
            self.config(APP_ENV="prod")

    def test_development_generates_ephemeral_secret_when_missing(self):
        environment, secret, _, generated = self.config(APP_ENV="development", SECRET_KEY=None)
        self.assertEqual(environment, "development")
        self.assertTrue(generated)
        self.assertNotEqual(secret, gastos.LEGACY_INSECURE_SECRET)
        self.assertGreaterEqual(len(secret), 32)

    def test_production_requires_secret(self):
        with self.assertRaisesRegex(RuntimeError, "SECRET_KEY must be configured in production"):
            self.config(SECRET_KEY=None)

    def test_runtime_config_rejects_old_placeholder_secret(self):
        with self.assertRaisesRegex(RuntimeError, "old development placeholder"):
            self.config(SECRET_KEY=gastos.LEGACY_INSECURE_SECRET)

    def test_production_requires_long_secret(self):
        with self.assertRaisesRegex(RuntimeError, "at least 32 characters"):
            self.config(SECRET_KEY="too-short")

    def test_production_requires_postgres(self):
        with self.assertRaisesRegex(RuntimeError, "persistent PostgreSQL"):
            self.config(DATABASE_URL="sqlite:///gastos.db")
        with self.assertRaisesRegex(RuntimeError, "persistent PostgreSQL"):
            self.config(DATABASE_URL="mysql://user:password@db.example.test/gastos")
        with self.assertRaisesRegex(RuntimeError, "DATABASE_URL must be configured"):
            self.config(DATABASE_URL=None)

    def test_production_requires_https_app_origin(self):
        with self.assertRaisesRegex(RuntimeError, "must be configured in production"):
            self.config(APP_BASE_URL=None)
        with self.assertRaisesRegex(RuntimeError, "public HTTPS origin"):
            self.config(APP_BASE_URL="http://gastos.example.test")
        with self.assertRaisesRegex(RuntimeError, "without a path"):
            self.config(APP_BASE_URL="https://gastos.example.test/app")

    def test_production_rejects_loopback_base_urls(self):
        with self.assertRaisesRegex(RuntimeError, "loopback or private host"):
            self.config(APP_BASE_URL="https://127.0.0.1:5000")
        with self.assertRaisesRegex(RuntimeError, "loopback or private host"):
            self.config(APP_BASE_URL="https://localhost:5000")

    def test_vercel_platform_url_overrides_a_loopback_app_base_url(self):
        env = dict(self.base_env)
        env.update(APP_BASE_URL="http://127.0.0.1:5000",
                   VERCEL_PROJECT_PRODUCTION_URL="gastos-leo-67cb.vercel.app")
        with patch.dict(os.environ, env, clear=True):
            environment, _, _, _ = gastos.runtime_config()
            self.assertEqual(environment, "production")
            self.assertEqual(gastos.configured_app_base_url(), "https://gastos-leo-67cb.vercel.app")

    def test_vercel_url_is_used_when_app_base_url_is_missing(self):
        env = dict(self.base_env)
        env.pop("APP_BASE_URL")
        env["VERCEL_URL"] = "gastos-preview-abc.vercel.app"
        with patch.dict(os.environ, env, clear=True):
            environment, _, _, _ = gastos.runtime_config()
            self.assertEqual(environment, "production")
            self.assertEqual(gastos.configured_app_base_url(), "https://gastos-preview-abc.vercel.app")

    def test_development_can_use_default_sqlite_and_test_can_use_memory(self):
        environment, _, url, _ = self.config(APP_ENV="development", DATABASE_URL=None)
        self.assertEqual(environment, "development")
        self.assertEqual(url, "sqlite:///gastos.db")
        environment, _, url, _ = self.config(APP_ENV="test", DATABASE_URL="sqlite:///:memory:")
        self.assertEqual(environment, "test")
        self.assertEqual(url, "sqlite:///:memory:")

    def test_postgres_url_is_normalized_for_psycopg2(self):
        environment, _, url, generated = self.config(DATABASE_URL="postgres://user:password@db.example.test/gastos")
        self.assertEqual(environment, "production")
        self.assertFalse(generated)
        self.assertEqual(url, "postgresql+psycopg2://user:password@db.example.test/gastos")


if __name__ == "__main__":
    unittest.main()
