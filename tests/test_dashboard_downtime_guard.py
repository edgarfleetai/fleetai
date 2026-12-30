import unittest
from datetime import datetime, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fleetai.models import Car, Downtime, Operation, DriverWalletTransaction
from fleetai.routes import _sync_daily_rent, reconcile_downtime_for_car, moscow_now
from dashboard.vehicle_status import meta, events

class DowntimeGuardTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine("sqlite:///:memory:")
        for model in (Car,Downtime,Operation,DriverWalletTransaction):
            model.__table__.create(self.engine)
        meta.create_all(self.engine)
    def tearDown(self):
        self.engine.dispose()
    def test_new_pause_wins_and_reverses_charge_once(self):
        now=moscow_now()
        day=now.date()
        start=day-timedelta(days=2)
        with Session(self.engine) as s:
            car=Car(code="621",driver="Test",status="Простой",daily_rent=1857)
            s.add(car)
            s.add(Operation(car_code="621",type="downtime_end",date=now-timedelta(days=4)))
            s.add(Downtime(car_code="621",start_date=datetime.combine(start,datetime.min.time()),end_date=now-timedelta(days=4),active=0,comment="[DASHBOARD_STATUS] test"))
            s.execute(events.insert().values(car_code="621",operation_key="test-key",recorded_at=now-timedelta(days=2),effective_date=start.isoformat(),old_status="Работает",new_status="Временно не эксплуатируется",old_driver="Test",detached=0,paused=1,balance=0,deposit=0,debt_created=0,actor="test",comment=""))
            s.add(DriverWalletTransaction(car_code="621",driver_name="Test",amount=0,transaction_type="daily_rent",comment="V7_START:"+(start-timedelta(days=1)).isoformat()))
            s.add(DriverWalletTransaction(car_code="621",driver_name="Test",amount=-1857,transaction_type="daily_rent",comment="DAILY_RENT:"+start.isoformat()))
            s.commit()
            row=reconcile_downtime_for_car(s,"621")
            self.assertIsNone(row.end_date)
            self.assertEqual(row.start_date.date(),start)
            _sync_daily_rent(s,car)
            _sync_daily_rent(s,car)
            rows=s.query(DriverWalletTransaction).all()
            self.assertEqual(sum(r.amount for r in rows),0)
            self.assertEqual(sum(r.transaction_type=="correction" for r in rows),1)
            self.assertEqual(sum(r.amount<0 for r in rows),1)
