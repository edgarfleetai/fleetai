from datetime import datetime
import unittest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from dashboard import notebook

class NotebookPostingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        with self.engine.begin() as c:
            c.execute(text("CREATE TABLE cars (code TEXT)"))
            c.execute(text("INSERT INTO cars VALUES ('404')"))
            c.execute(text("CREATE TABLE payments (id INTEGER PRIMARY KEY, amount INTEGER)"))
        self.day = "2026-12-29"
        notebook.save(self.engine, self.day, "404 получил 4500", 0)
        self.entry = notebook.analyze(self.engine, "404 получил 4500")[0]

    def tearDown(self):
        self.engine.dispose()

    def post(self, op_id, fail=False):
        with notebook.posting(self.engine, self.day, self.entry["key"]):
            with Session(self.engine) as s:
                s.execute(text("INSERT INTO payments VALUES (:id,4500)"), {"id":op_id})
                notebook.record_operation(s, op_id)
                if fail:
                    s.rollback()
                else:
                    s.commit()

    def test_success_and_duplicate(self):
        self.post(1)
        self.assertEqual(notebook.get_entry(self.engine,self.day,self.entry["key"])[1],"Записано. Операция #1")
        with self.assertRaises(IntegrityError):
            self.post(2)
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM payments")).scalar(),1)

    def test_failure_leaves_draft(self):
        self.post(1,fail=True)
        self.assertIsNone(notebook.get_entry(self.engine,self.day,self.entry["key"])[1])
        self.post(2)
        self.assertEqual(notebook.read(self.engine,self.day)["marks"][self.entry["key"]],"Записано. Операция #2")

    def test_unknown_entry(self):
        with self.assertRaises(ValueError):
            notebook.get_entry(self.engine,self.day,"0"*64)
