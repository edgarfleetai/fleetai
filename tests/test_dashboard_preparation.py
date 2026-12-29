from datetime import timedelta
import unittest
from sqlalchemy import create_engine, text
from dashboard import preparation, ops
from fleetai.parser import parse_message

class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine("sqlite:///:memory:")
        with self.engine.begin() as c:
            c.execute(text("CREATE TABLE cars (code TEXT, driver TEXT, owner_type TEXT, purchase_date TEXT)"))
            c.execute(text("INSERT INTO cars VALUES ('655','','investor',:d),('256','','own',:d)"), {"d":preparation.today().isoformat()})

    def tearDown(self):
        self.engine.dispose()

    def test_enable_disable_and_expiry(self):
        self.assertFalse(preparation.get(self.engine,"655")["active"])
        end=(preparation.today()+timedelta(days=29)).isoformat()
        self.assertTrue(preparation.set_period(self.engine,"655",True,end)["active"])
        self.assertEqual(preparation.active_codes(self.engine),{"655"})
        with self.assertRaises(ValueError):
            preparation.set_period(self.engine,"256",True,end)
        preparation.set_period(self.engine,"655",False,end)
        self.assertEqual(preparation.active_codes(self.engine),set())

    def test_preview_commit_and_reparse(self):
        preparation.set_period(self.engine,"655",True,preparation.today().isoformat())
        command="655 заказ-наряд: масло=2500; фильтр=500"
        item=ops.parse_all(command,self.engine)[0]
        self.assertTrue(item["preparation"])
        saved=[]
        def save(data):
            saved.append(data)
            return {"ok":True}
        ok,_=ops.commit(command,"test-preparation-funded",self.engine,save=save)
        self.assertTrue(ok)
        self.assertEqual(saved[0]["share_type"],"investor_only")
        self.assertEqual(parse_message(saved[0]["raw"])["share_type"],"investor_only")
        self.assertEqual(parse_message(saved[0]["raw"])["total"],3000)
        ok,_=ops.commit(command,"test-preparation-shared",self.engine,save=save,allocations=[{"preparation_funding":"shared"}])
        self.assertTrue(ok)
        self.assertEqual(saved[1]["share_type"],"shared")
        self.assertEqual(parse_message(saved[1]["raw"])["share_type"],"shared")
        self.assertFalse(ops.parse_all("655 получил 10000",self.engine)[0]["preparation"])
