"""Dependency-light workbook contract tests; run with python -m unittest tests.test_workbook."""
from datetime import date
from io import BytesIO
import unittest
from openpyxl import Workbook
from portal.workbook import parse_workbook

class WorkbookContractTests(unittest.TestCase):
    def fixture(self):
        b=Workbook();s=b.active;s.title='Employees';s.append(['Surname, Firstname','F/M','Department','Direct','Start Date','Resigned','Induction','In#','WHS','WHS']);s.append(['Example Employee','X','Production','Y',date(2023,1,1),'N',date(2023,1,2),42,date(2024,1,1),date(2025,1,1)]);s.append(['Summary',None,None,None,None,None,None,None,42,None]);buf=BytesIO();b.save(buf);return buf
    def test_repeated_columns_and_dates(self):
        result=parse_workbook(self.fixture(),'Employees','fixture');self.assertEqual(result['employees'],1);self.assertEqual(result['records'],3);self.assertEqual(result['skipped'],1);self.assertEqual([x[2] for x in result['rows'][0]['history']],['G2','I2','J2'])
    def test_stable_identity(self):
        a=parse_workbook(self.fixture(),'Employees','a');b=parse_workbook(self.fixture(),'Employees','b');self.assertEqual(a['rows'][0]['code'],b['rows'][0]['code'])
    def test_unknown_sheet(self):
        with self.assertRaises(ValueError):parse_workbook(self.fixture(),'Unknown','a')
if __name__=='__main__':unittest.main()
