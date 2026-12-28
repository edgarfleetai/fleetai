"""Downtime entered after the rent was charged gives the money back exactly once."""
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from dashboard import accrual
from fleetai.models import Base, Car, Downtime, DriverWalletTransaction as Tx
from fleetai.routes import _sync_daily_rent, moscow_now


def test_late_downtime_is_refunded_once(monkeypatch):
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    today = moscow_now().date()
    at = lambda n: datetime.combine(today - timedelta(days=n), datetime.min.time())
    monkeypatch.setattr(accrual, 'REFUND_FROM', at(30).date())
    with Session(engine) as s:
        car = Car(code='404', driver='x', daily_rent=2000)
        s.add(car)
        s.add(Tx(car_code='404', driver_name='x', amount=0, transaction_type='daily_rent',
                 comment=f'V7_START:{at(4).date()}'))
        s.commit()
        _sync_daily_rent(s, car)

        def total():
            return sum(t.amount for t in s.query(Tx).all())

        assert total() == -8000
        row = Downtime(car_code='404', start_date=at(2))
        s.add(row)
        s.commit()
        assert accrual.refund_downtime(s, car) == (3, 6000) and total() == -2000
        assert accrual.refund_downtime(s, car) == (0, 0)
        s.delete(row)                                   # entered by mistake: charged again
        s.commit()
        assert accrual.refund_downtime(s, car) == (-3, -6000) and total() == -8000
        s.add(Tx(car_code='404', driver_name='x', amount=0, transaction_type='correction', source='balance_set'))
        s.add(Downtime(car_code='404', start_date=at(2)))
        s.commit()
        assert accrual.refund_downtime(s, car) == (0, 0)   # already settled by the owner
