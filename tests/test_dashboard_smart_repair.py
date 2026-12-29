import unittest
from dashboard.ops import smart_repairs
from dashboard.notebook import parse

class SmartRepairTests(unittest.TestCase):
    codes = ["655","256","464","404","550"]

    def test_multiple_cars(self):
        rows = smart_repairs("655 масло 2500 фильтр 500 замена 700 256 передние диски 4200 колодки 1800 работа 1600 464 стойки 3000 замена 800", self.codes)
        self.assertEqual([r["car"] for _,r in rows], ["655","256","464"])
        self.assertEqual([r["amount"] for _,r in rows], [3700,7600,3800])

    def test_comma_and_thousands(self):
        rows = smart_repairs("404 масло 2 500, фильтр 50, замена 700",self.codes)
        self.assertEqual(rows[0][1]["amount"],3250)

    def test_code_price_ambiguity(self):
        with self.assertRaises(ValueError):
            smart_repairs("404 работа 550 материал 3900",self.codes)

    def test_explicit_commands(self):
        self.assertIsNone(smart_repairs("404 заказ-наряд: масло=2500",self.codes))
        self.assertIsNone(smart_repairs("404 получил 13000",self.codes))
        self.assertIsNone(smart_repairs("404 ремонт колодок 2500 / 550 мойка 500",self.codes))

    def test_preparation_fuel_parts_registration(self):
        rows = smart_repairs("256 заправка 1500 колодки 1800 госпошлина 3000",self.codes)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][1]["amount"],6300)
        self.assertEqual(rows[0][1]["parts"],[
            {"name":"заправка","amount":1500},
            {"name":"колодки","amount":1800},
            {"name":"госпошлина","amount":3000},
        ])

    def test_standalone_preparation_expenses(self):
        for raw in ("256 заправка 1500","256 госпошлина 3000"):
            self.assertEqual(len(smart_repairs(raw,self.codes)),1)
