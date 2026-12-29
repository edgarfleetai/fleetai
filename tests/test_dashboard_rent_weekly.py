from datetime import date, datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fleetai.models import Operation
from dashboard.rent import weekly_payments
import unittest

class WeeklyRentTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Operation.__table__.create(self.engine)

    def tearDown(self):
        self.engine.dispose()

    def add(self, day, amount, category="Аренда", raw="", kind="income", car="404"):
        with Session(self.engine) as s:
            s.add(Operation(date=datetime(2026,12,day,12), car_code=car,
                            type=kind, category=category, amount=amount, raw_message=raw))
            s.commit()

    def test_calendar_week_and_exclusions(self):
        self.add(27,1000)
        self.add(28,5000)
        self.add(29,3000,"Доход","404 получил 3000")
        self.add(29,1000,"Доход","404 получил 1000 залог")
        self.add(29,500,"Аренда","",kind="expense")
        self.add(29,600,"Вознаграждение парка","")
        self.add(29,400,"Аренда","",car="550")
        result = weekly_payments(self.engine,today=date(2026,12,29))
        self.assertEqual((result["start"],result["end"]),("2026-12-28","2027-01-03"))
        rows = {r["code"]:r for r in result["rows"]}
        self.assertEqual(rows["404"]["paid"],800000)
        self.assertEqual(rows["404"]["legacy"],300000)
        self.assertEqual(rows["550"]["paid"],40000)

    def test_previous_week(self):
        self.add(21,1000)
        self.add(27,2000)
        self.add(28,3000)
        result = weekly_payments(self.engine,-1,today=date(2026,12,29))
        self.assertEqual(result["rows"][0]["paid"],300000)

    def test_invalid_offset(self):
        with self.assertRaises(ValueError):
            weekly_payments(self.engine,1)
