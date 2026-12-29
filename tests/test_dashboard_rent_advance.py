import unittest
from dashboard.rent import advance_status

class RentalAdvanceTests(unittest.TestCase):
    def test_paid(self):
        self.assertEqual(advance_status(14000,2000,14000),{"status":"paid","target":1400000,"missing":0})
    def test_partial(self):
        self.assertEqual(advance_status(7000,2000,14000)["missing"],700000)
        self.assertEqual(advance_status(7000,2000,14000)["status"],"partial")
    def test_negative(self):
        self.assertEqual(advance_status(-3000,2000,14000),{"status":"unpaid","target":1400000,"missing":1700000})
    def test_daily_tariff(self):
        self.assertEqual(advance_status(14000,2000,0)["status"],"paid")
    def test_unknown_tariff(self):
        self.assertEqual(advance_status(0,0,0)["status"],"unknown")
