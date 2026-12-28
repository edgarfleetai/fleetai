import unittest
from sqlalchemy import create_engine, inspect
from dashboard import notebook

class NotebookTests(unittest.TestCase):
    def setUp(self):
        self.codes = ["686", "550", "703", "404", "665", "621"]
        self.engine = create_engine("sqlite:///:memory:")

    def tearDown(self):
        self.engine.dispose()

    def test_context_and_unpaid(self):
        rows = notebook.parse("686 замена краба\nработа 3000 не оплачено\nматериал 3900\n550 стойка 1000 работа 4500", self.codes)
        self.assertEqual([r["car"] for r in rows], ["686", "686", "686", "550"])
        self.assertEqual(rows[1]["kind"], "review")
        self.assertEqual(rows[2]["amount"], 3900)
        self.assertEqual(rows[3]["amount"], 5500)

    def test_income_and_liters(self):
        rows = notebook.parse("703 получил 10000\n404 доливка масла 1 литр 700", self.codes)
        self.assertEqual([(r["kind"],r["amount"]) for r in rows], [("income",10000),("expense",700)])

    def test_ambiguous_inline_code(self):
        rows = notebook.parse("686 работа 550 материал 3900", self.codes)
        self.assertTrue(all(r["kind"] == "review" for r in rows))

    def test_task_and_unknown(self):
        rows = notebook.parse("665 надо купить привод\n621 3500\n999 ремонт 3000", self.codes)
        self.assertEqual([r["kind"] for r in rows], ["task","review","review"])

    def test_itemized_amounts(self):
        row = notebook.parse("404 масло 2500 фильтр 500 замена 700", self.codes)[0]
        self.assertEqual(row["amount"], 3700)
        self.assertEqual(row["parts"], [
            {"name": "масло", "amount": 2500},
            {"name": "фильтр", "amount": 500},
            {"name": "замена", "amount": 700},
        ])

    def test_grouped_amounts_and_small_prices(self):
        row = notebook.parse("404 масло 2 500 фильтр 50 замена 700", self.codes)[0]
        self.assertEqual(row["amount"], 3250)

    def test_mileage_and_units_not_money(self):
        row = notebook.parse("404 пробег 250000 км масло 2 литра 1400 фильтр 50", self.codes)[0]
        self.assertEqual(row["amount"], 1450)

    def test_agreed_work_order_exact_prices(self):
        from fleetai.parser import parse_message
        from fleetai.routes import enforce_repair_total_from_raw
        data = parse_message("404 заказ-наряд: масло=3000; фильтр=700; замена=1000")
        self.assertEqual(data["type"], "repair")
        self.assertEqual(data["total"], 4700)
        self.assertEqual([p["price"] for p in data["parts"]], [3000, 700, 1000])
        self.assertEqual(enforce_repair_total_from_raw(data)["total"], 4700)
        self.assertEqual([p["price"] for p in data["parts"]], [3000, 700, 1000])

    def test_agreed_work_order_same_price_as_car_code(self):
        from fleetai.parser import parse_message
        from fleetai.routes import enforce_repair_total_from_raw
        data = parse_message("404 заказ-наряд: фильтр=404; работа=700; скидочная позиция=0")
        self.assertEqual(enforce_repair_total_from_raw(data)["total"], 1104)
        self.assertEqual([p["price"] for p in data["parts"]], [404, 700, 0])

    def test_malformed_work_order_rejected(self):
        from fleetai.parser import parse_message
        for raw in ("404 заказ-наряд: масло=-100", "404 заказ-наряд: масло=abc",
                    "404 заказ-наряд: масло=0", "404 заказ-наряд: масло=500;"):
            self.assertEqual(parse_message(raw)["type"], "unknown")

    def test_persistence_revision_and_marks(self):
        day = "2026-12-29"
        self.assertEqual(notebook.read(self.engine, day)["revision"], 0)
        self.assertEqual(notebook.save(self.engine,day,"703 получил 10000",0),1)
        with self.assertRaises(ValueError):
            notebook.save(self.engine,day,"stale",0)
        self.assertEqual(notebook.read(self.engine,day)["body"],"703 получил 10000")
        key = notebook.parse("703 получил 10000",self.codes)[0]["key"]
        notebook.mark(self.engine,day,key,"Проверено")
        self.assertEqual(notebook.read(self.engine,day)["marks"][key],"Проверено")
        self.assertFalse(inspect(self.engine).has_table("operations"))

if __name__ == "__main__":
    unittest.main()
