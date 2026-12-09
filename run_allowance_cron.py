"""Run scheduled family allowance payouts from the production database."""

import app as gastos


def main():
    with gastos.app.app_context():
        count = gastos.process_due_allowances()
        gastos.db.session.commit()
        print(f"Recurring allowance periods paid: {count}")


if __name__ == "__main__":
    main()
