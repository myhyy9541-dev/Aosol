import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from aosol_core import AssetStore, valuation
from aosol_excel import TEMPLATE_COLUMNS, export_assets_workbook, export_import_template, export_report_csv, export_report_workbook, parse_import_file
from aosol_reports import build_asset_report, report_view


def sample(**updates):
    asset = {
        "id": "asset-1", "code": "AST-001", "name": "أصل اختباري", "category": "المباني والإنشاءات",
        "purchaseDate": "2024-01-01", "inServiceDate": "2024-01-01", "purchaseCost": 12000,
        "additionalCosts": 0, "salvageValue": 2000, "usefulLifeYears": 5,
        "depreciationMethod": "straight_line", "startDepreciationRule": "mid_month_15",
        "status": "active", "department": "الإدارة العامة", "location": "المقر", "custodian": "مسؤول",
    }
    asset.update(updates)
    return asset


class PeriodReportTests(unittest.TestCase):
    def test_monthly_valuation_accrues_month_by_month(self):
        asset = sample()
        jan = valuation(asset, date(2024, 1, 31))
        dec = valuation(asset, date(2024, 12, 31))
        self.assertAlmostEqual(jan["accumulatedDepreciation"], 2000 / 12, places=2)
        self.assertAlmostEqual(dec["accumulatedDepreciation"], 2000, places=2)

    def test_period_report_reconciles_straight_line_movement(self):
        report = build_asset_report([sample()], date(2025, 1, 1), date(2025, 12, 31))
        row = report["details"][0]
        self.assertAlmostEqual(row["openingBookValue"], 10000, places=2)
        self.assertAlmostEqual(row["periodExpense"], 2000, places=2)
        self.assertAlmostEqual(row["endingBookValue"], 8000, places=2)
        self.assertEqual(report["totals"]["assetCount"], 1)
        self.assertEqual(report["categories"][0]["group"], "المباني والإنشاءات")

    def test_historical_disposal_is_reported_at_disposal_date(self):
        asset = sample()
        at_disposal = valuation(asset, date(2025, 6, 30))
        asset["status"] = "disposed"
        asset["disposal"] = {
            "disposalDate": "2025-06-30", "bookValueAtDisposal": at_disposal["netBookValue"],
            "accumulatedAtDisposal": at_disposal["accumulatedDepreciation"], "salePrice": 9500,
            "disposalCosts": 100, "gainLoss": 9500 - 100 - at_disposal["netBookValue"], "disposalType": "sale",
        }
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual(report["totals"]["disposedCount"], 1)
        self.assertAlmostEqual(report["details"][0]["periodExpense"], 1000, places=2)
        self.assertAlmostEqual(report["details"][0]["endingBookValue"], 0, places=2)
        self.assertAlmostEqual(report["disposals"][0]["bookValue"], at_disposal["netBookValue"], places=2)
        self.assertEqual(report_view(report, "الاستبعادات")[0][0], "تاريخ الاستبعاد")

    def test_units_of_production_report_discloses_missing_period_history(self):
        asset = sample(depreciationMethod="units_of_production", totalEstimatedUnits=1000, producedUnitsToDate=200)
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual(report["details"][0]["periodExpense"], 0)
        self.assertTrue(report["notes"])
        self.assertEqual(report["totals"]["unitMethodCount"], 1)


class ExcelImportExportTests(unittest.TestCase):
    def _write_template_row(self, sheet, row_number, values):
        for col, (key, _header, _kind) in enumerate(TEMPLATE_COLUMNS, start=1):
            sheet.cell(row_number, col, values.get(key))

    def _valid_values(self, **updates):
        values = {
            "code": "AST-NEW", "accountCode": "1500", "name": "أصل مستورد", "category": "المباني والإنشاءات",
            "purchaseDate": "2024-01-01", "inServiceDate": "2024-01-01", "purchaseCost": 12000,
            "additionalCosts": 100, "salvageValue": 2000, "usefulLifeYears": 5,
            "depreciationMethod": "القسط الثابت", "startDepreciationRule": "منتصف الشهر (١–١٥)", "status": "نشط",
            "department": "الإدارة العامة", "location": "المقر", "custodian": "مسؤول",
        }
        values.update(updates)
        return values

    def test_template_is_rtl_validated_and_importable_with_row_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "template.xlsx"
            export_import_template(path)
            workbook = load_workbook(path)
            sheet = workbook["قالب الأصول"]
            self.assertTrue(sheet.sheet_view.rightToLeft)
            self.assertGreaterEqual(len(sheet.data_validations.dataValidation), 10)
            self._write_template_row(sheet, 2, self._valid_values())
            self._write_template_row(sheet, 3, self._valid_values(name="مكرر"))
            self._write_template_row(sheet, 4, self._valid_values(code="AST-BAD", purchaseCost=-2))
            workbook.save(path)

            batch = parse_import_file(path)
            self.assertEqual(batch["validCount"], 1)
            self.assertEqual(batch["issueCount"], 2)
            self.assertEqual(batch["duplicateCount"], 1)
            self.assertEqual(batch["assets"][0]["purchaseCost"], 12000)
            self.assertEqual(batch["assets"][0]["department"], "الإدارة العامة")
            self.assertEqual(batch["assets"][0]["accountCode"], "1500")

    def test_template_rate_mode_conditional_validations_and_rate_import(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rate-template.xlsx"
            export_import_template(path)
            workbook = load_workbook(path)
            sheet = workbook["قالب الأصول"]
            custom_formulas = [dv.formula1 for dv in sheet.data_validations.dataValidation if dv.type == "custom"]
            self.assertGreaterEqual(len(custom_formulas), 2)
            self.assertTrue(any("0.1" in formula and "100" in formula for formula in custom_formulas))
            self._write_template_row(sheet, 2, self._valid_values(depreciationInputMode="rate", annualDepreciationRate=20, usefulLifeYears=None))
            workbook.save(path)
            batch = parse_import_file(path)
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            rate_asset = batch["assets"][0]
            self.assertEqual(rate_asset["depreciationInputMode"], "rate")
            self.assertEqual(rate_asset["annualDepreciationRate"], 20)
            self.assertEqual(rate_asset["usefulLifeYears"], 5)

    def test_invalid_rate_values_are_rejected_during_import(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-rate.xlsx"
            for invalid_rate in (0.09, 100.01, "not-a-rate"):
                export_import_template(path)
                workbook = load_workbook(path)
                self._write_template_row(workbook["قالب الأصول"], 2, self._valid_values(
                    depreciationInputMode="rate", annualDepreciationRate=invalid_rate, usefulLifeYears=None,
                ))
                workbook.save(path)
                batch = parse_import_file(path)
                self.assertEqual(batch["validCount"], 0)
                self.assertEqual(batch["issueCount"], 1)
                self.assertIn("المعدل", batch["issues"][0]["reason"])

    def test_web_template_rate_mode_imports_without_losing_basis(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "web-template.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append([
                "كود الأصل (اختياري)", "اسم الأصل (إلزامي)", "تصنيف وفئة الأصل (إلزامي)",
                "تاريخ الشراء (YYYY-MM-DD)", "تاريخ بدء التشغيل (YYYY-MM-DD)", "تكلفة الشراء الأصلية",
                "تكاليف إضافية (نقل وتركيب)", "قيمة الخردة / النفاية", "أساس إدخال القسط الثابت (years أو rate)",
                "معدل الإهلاك السنوي من القيمة القابلة للإهلاك % (0.1 إلى 100)", "العمر الإنتاجي (سنوات)",
                "طريقة الإهلاك", "سياسة بدء الإهلاك (قاعدة 15 يوم)",
            ])
            sheet.append([
                "AST-WEB-1", "أصل ويب", "المباني والإنشاءات", "2024-01-01", "2024-01-01", 12000,
                100, 2000, "rate", 20, 5, "القسط الثابت", "منتصف الشهر (١–١٥)",
            ])
            workbook.save(path)
            batch = parse_import_file(path)
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            self.assertEqual(batch["assets"][0]["depreciationInputMode"], "rate")
            self.assertEqual(batch["assets"][0]["annualDepreciationRate"], 20)

    def test_python_asset_register_round_trip_preserves_rate_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "register.xlsx"
            asset = sample(additionalCosts=100, depreciationInputMode="rate", annualDepreciationRate=20)
            export_assets_workbook(path, [asset], "شركة الاختبار", "ريال يمني")
            batch = parse_import_file(path)
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            self.assertEqual(batch["assets"][0]["depreciationInputMode"], "rate")
            self.assertEqual(batch["assets"][0]["annualDepreciationRate"], 20)

    def test_custom_category_is_in_excel_dropdown_and_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom-categories.xlsx"
            categories = ["المباني والإنشاءات", "الأجهزة الطبية والمخبرية"]
            export_import_template(path, categories)
            workbook = load_workbook(path)
            self.assertEqual(workbook["قوائم"].sheet_state, "hidden")
            self.assertEqual(workbook.defined_names["AosolCategoryOptions"].attr_text, "'قوائم'!$A$1:$A$2")
            self._write_template_row(workbook["قالب الأصول"], 2, self._valid_values(category="الأجهزة الطبية والمخبرية"))
            workbook.save(path)
            batch = parse_import_file(path, categories=categories)
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            self.assertEqual(batch["assets"][0]["category"], "الأجهزة الطبية والمخبرية")

    def test_disposed_asset_import_restores_disposal_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "template.xlsx"
            export_import_template(path)
            workbook = load_workbook(path)
            self._write_template_row(workbook["قالب الأصول"], 2, self._valid_values(
                status="مستبعد", disposalDate="2025-06-30", disposalType="بيع", salePrice=9000,
                disposalCosts=100, bookValueAtDisposal=8500, accumulatedAtDisposal=3600, buyerName="شركة",
            ))
            workbook.save(path)
            batch = parse_import_file(path)
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            self.assertEqual(batch["assets"][0]["disposal"]["disposalDate"], "2025-06-30")
            self.assertAlmostEqual(batch["assets"][0]["disposal"]["gainLoss"], 400)

    def test_asset_and_period_workbooks_have_rtl_summaries_and_details(self):
        asset = sample()
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        with tempfile.TemporaryDirectory() as directory:
            register_path = Path(directory) / "register.xlsx"
            report_path = Path(directory) / "report.xlsx"
            export_assets_workbook(register_path, [asset], "شركة الاختبار", "ريال يمني")
            export_report_workbook(report_path, report, "شركة الاختبار", "ريال يمني")
            register = load_workbook(register_path)
            period = load_workbook(report_path)
            self.assertEqual(len(register.sheetnames), 6)
            self.assertTrue(all(register[s].sheet_view.rightToLeft for s in register.sheetnames))
            self.assertIn("ملخص الفئات", register.sheetnames)
            self.assertEqual(len(period.sheetnames), 6)
            self.assertTrue(all(period[s].sheet_view.rightToLeft for s in period.sheetnames))
            self.assertEqual(period["التفاصيل"].cell(6, 3).value, "أصل اختباري")
            self.assertTrue(period["الملخص التنفيذي"]._charts)

    def test_rate_mode_is_carried_through_csv_excel_and_period_reports(self):
        asset = sample(purchaseCost=12000, additionalCosts=3000, salvageValue=2000,
                       depreciationInputMode="rate", annualDepreciationRate=20,
                       usefulLifeYears=5.0)
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        headers, rows, _ = report_view(report, "الإهلاك للفترة")
        self.assertIn("أساس الإدخال", headers)
        self.assertIn("المعدل السنوي من القيمة القابلة للإهلاك (%)", headers)
        self.assertIn("نسبة سنوية من القيمة القابلة للإهلاك", rows[0])
        self.assertIn(20, rows[0])
        movement_headers, movement_rows, _ = report_view(report, "حركة الأصول للفترة")
        self.assertIn("أساس الإهلاك", movement_headers)
        self.assertIn(20, movement_rows[0])
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "assets.csv"
            from aosol_core import export_csv
            export_csv(csv_path, [asset])
            with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                csv_row = next(csv.DictReader(stream))
            self.assertEqual(csv_row["depreciationInputMode"], "rate")
            self.assertEqual(float(csv_row["annualDepreciationRate"]), 20)
            imported = parse_import_file(csv_path)
            self.assertEqual(imported["validCount"], 1, imported["issues"])
            self.assertEqual(imported["assets"][0]["annualDepreciationRate"], 20)

            register_path = Path(directory) / "register.xlsx"
            report_path = Path(directory) / "period.xlsx"
            custom_path = Path(directory) / "custom.xlsx"
            export_assets_workbook(register_path, [asset], "شركة الاختبار", "ريال يمني")
            export_report_workbook(report_path, report, "شركة الاختبار", "ريال يمني", "الإهلاك للفترة")
            from aosol_excel import export_custom_period_workbook
            export_custom_period_workbook(
                custom_path, [asset], "شركة الاختبار", "ريال يمني", date(2025, 1, 1), date(2025, 12, 31),
                columns=["code", "inputBasisLabel", "annualDepreciationRate"],
                include_overall=False, include_periods=False, include_details=True,
                include_accounts=False, include_categories=False, include_departments=False,
            )
            register = load_workbook(register_path, data_only=True)
            self.assertEqual(register["سجل الأصول"].cell(6, 11).value, "النسبة من القيمة القابلة للإهلاك")
            self.assertEqual(register["سجل الأصول"].cell(6, 12).value, 20)
            self.assertEqual(register["جدول الإهلاك"].cell(6, 10).value, "النسبة من القيمة القابلة للإهلاك")
            period = load_workbook(report_path, data_only=True)
            period_headers = [period["التفاصيل"].cell(5, col).value for col in range(1, period["التفاصيل"].max_column + 1)]
            rate_col = period_headers.index("المعدل السنوي من القيمة القابلة للإهلاك (%)") + 1
            self.assertEqual(period["التفاصيل"].cell(6, rate_col).value, 20)
            self.assertEqual(period["التفاصيل"].cell(6, rate_col).number_format, '0.00"%"')
            custom = load_workbook(custom_path, data_only=True)["تفاصيل الأصول"]
            self.assertEqual(custom.cell(6, 3).value, 20)
            self.assertEqual(custom.cell(6, 3).number_format, '0.00"%"')

    def test_configured_decimal_precision_changes_display_not_report_values(self):
        asset = sample(purchaseCost=12000.123456, additionalCosts=0.123456, salvageValue=2000.000001)
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        headers, rows, _ = report_view(report, "حركة الأصول للفترة")
        amount_column = next(index for index, header in enumerate(headers) if "التكلفة" in header) + 1
        expected_raw_value = rows[0][amount_column - 1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            register_path = root / "register.xlsx"
            report_path = root / "report.xlsx"
            custom_path = root / "custom.xlsx"
            csv_path = root / "report.csv"
            export_assets_workbook(register_path, [asset], "شركة الاختبار", "ريال يمني", decimals=3)
            export_report_workbook(report_path, report, "شركة الاختبار", "ريال يمني", decimals=3)
            from aosol_excel import export_custom_period_workbook
            export_custom_period_workbook(
                custom_path, [asset], "شركة الاختبار", "ريال يمني", date(2025, 1, 1), date(2025, 12, 31),
                columns=["code", "totalCost"], include_overall=False, include_periods=False,
                include_details=True, include_accounts=False, include_categories=False,
                include_departments=False, decimals=3,
            )
            export_report_csv(csv_path, report, "حركة الأصول للفترة", decimals=3)

            register = load_workbook(register_path, data_only=True)
            self.assertEqual(register["سجل الأصول"]["G6"].value, 12000.123456)
            self.assertEqual(register["سجل الأصول"]["G6"].number_format, "#,##0.000;[Red](#,##0.000);-")
            period = load_workbook(report_path, data_only=True)
            cell = period["التفاصيل"].cell(6, amount_column)
            self.assertAlmostEqual(cell.value, expected_raw_value, places=8)
            self.assertEqual(cell.number_format, "#,##0.000;[Red](#,##0.000);-")
            custom = load_workbook(custom_path, data_only=True)["تفاصيل الأصول"]
            self.assertAlmostEqual(custom["B6"].value, asset["purchaseCost"] + asset["additionalCosts"], places=8)
            self.assertEqual(custom["B6"].number_format, "#,##0.000;[Red](#,##0.000);-")
            with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                csv_rows = list(csv.reader(stream))
            self.assertEqual(csv_rows[1][amount_column - 1], f"{expected_raw_value:.3f}")

            from aosol_core import export_csv
            asset_csv_path = root / "assets.csv"
            export_csv(asset_csv_path, [asset], decimals=3)
            with asset_csv_path.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(next(csv.DictReader(stream))["purchaseCost"], "12000.123")

    def test_decimal_places_setting_is_included_in_backup_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            source = AssetStore(Path(directory) / "source.db")
            source.set_setting("decimal_places", "4")
            backup = source.backup_data()
            self.assertEqual(backup["settings"]["decimalPlaces"], "4")
            target = AssetStore(Path(directory) / "target.db")
            target.restore(backup, replace=True)
            self.assertEqual(target.get_setting("decimal_places"), "4")
            source.close()
            target.close()

    def test_formula_like_asset_text_is_plain_text_in_all_report_exports(self):
        payload = '=HYPERLINK("https://example.invalid", "open")'
        asset = sample(name=payload, category="@SUM(1,1)")
        report = build_asset_report([asset], date(2025, 1, 1), date(2025, 12, 31))
        with tempfile.TemporaryDirectory() as directory:
            register_path = Path(directory) / "register.xlsx"
            period_path = Path(directory) / "report.xlsx"
            csv_path = Path(directory) / "report.csv"
            export_assets_workbook(register_path, [asset], "شركة الاختبار", "ريال يمني")
            export_report_workbook(period_path, report, "شركة الاختبار", "ريال يمني")
            export_report_csv(csv_path, report, "حركة الأصول للفترة")

            register = load_workbook(register_path, data_only=False)
            details = register["سجل الأصول"]
            self.assertEqual(details["C6"].value, payload)
            self.assertEqual(details["C6"].data_type, "s")
            self.assertEqual(details["C6"].data_type, "s")
            self.assertEqual(register["نظرة عامة"]["B20"].value, "@SUM(1,1)")
            self.assertEqual(register["نظرة عامة"]["B20"].data_type, "s")

            period = load_workbook(period_path, data_only=False)
            self.assertEqual(period["التفاصيل"]["C6"].value, payload)
            self.assertEqual(period["التفاصيل"]["C6"].data_type, "s")
            with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
            self.assertEqual(rows[1][2], "'" + payload)

    def test_save_many_rolls_back_every_asset_on_duplicate_code(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AssetStore(Path(directory) / "store.db")
            store.save(sample())
            with self.assertRaises(Exception):
                store.save_many([sample(id="new-id", code="AST-002"), sample(id="dup-id", code="AST-001")])
            self.assertEqual({item["code"] for item in store.all()}, {"AST-001"})
            store.close()

    def test_backup_restore_preserves_company_legal_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            source = AssetStore(Path(directory) / "source.db")
            source.set_setting("company_name", "شركة اختبار")
            source.set_setting("commercial_reg", "CR-2048")
            source.set_setting("tax_number", "TAX-9911")
            source.set_setting("currency", "ريال سعودي")
            backup = source.backup_data()
            target = AssetStore(Path(directory) / "target.db")
            target.restore(backup, replace=True)
            self.assertEqual(target.get_setting("company_name"), "شركة اختبار")
            self.assertEqual(target.get_setting("commercial_reg"), "CR-2048")
            self.assertEqual(target.get_setting("tax_number"), "TAX-9911")
            self.assertEqual(target.get_setting("currency"), "ريال سعودي")
            source.close()
            target.close()

    def test_addition_order_is_persistent_and_legacy_rows_migrate_in_rowid_order(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "legacy.db"
            import json
            import sqlite3
            connection = sqlite3.connect(db_path)
            connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL)")
            for asset_id, code, name in (("old-1", "OLD-1", "Zulu"), ("old-2", "OLD-2", "Alpha")):
                payload = sample(id=asset_id, code=code, name=name)
                connection.execute("INSERT INTO assets VALUES(?,?,?,?,?)", (asset_id, code, name, json.dumps(payload), "2024-01-01T00:00:00"))
            connection.commit()
            connection.close()

            store = AssetStore(db_path)
            self.assertEqual([item["code"] for item in store.all()], ["OLD-1", "OLD-2"])
            self.assertEqual([item["additionOrder"] for item in store.all()], [1, 2])
            store.save(sample(id="old-1", code="OLD-1", name="Renamed"))
            store.save(sample(id="new-3", code="NEW-3", name="Third"))
            store.close()

            reopened = AssetStore(db_path)
            self.assertEqual([item["code"] for item in reopened.all()], ["OLD-1", "OLD-2", "NEW-3"])
            self.assertEqual([item["additionOrder"] for item in reopened.all()], [1, 2, 3])
            reopened.close()

    def test_upsert_many_matches_codes_case_insensitively_and_preserves_blanks(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AssetStore(Path(directory) / "store.db")
            store.save(sample(id="persisted", code="AST-OLD", name="الاسم الأصلي", department="الإدارة الأصلية"))
            before = store.all()[0]
            result = store.upsert_many([
                {"code": "ast-old", "name": "", "department": "", "location": "موقع جديد"},
                sample(id="new-id", code="AST-NEW", name="أصل جديد", purchaseCost=500),
            ])
            self.assertEqual(result, {"added": 1, "updated": 1})
            items = store.all()
            existing = next(item for item in items if item["code"].casefold() == "ast-old")
            self.assertEqual(existing["id"], "persisted")
            self.assertEqual(existing["additionOrder"], before["additionOrder"])
            self.assertEqual(existing["name"], "الاسم الأصلي")
            self.assertEqual(existing["department"], "الإدارة الأصلية")
            self.assertEqual(existing["location"], "موقع جديد")
            self.assertEqual([item["additionOrder"] for item in items], [1, 2])
            with self.assertRaises(ValueError):
                store.upsert_many([sample(id="x-1", code="AST-X", name="X"), sample(id="x-2", code="ast-x", name="duplicate")])
            self.assertEqual(len(store.all()), 2)
            store.close()

    def test_upsert_rejects_incomplete_rate_or_disposal_updates_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AssetStore(Path(directory) / "store.db")
            original = sample(id="persisted", code="AST-OLD")
            store.save(original)
            with self.assertRaisesRegex(ValueError, "المعدل السنوي"):
                store.upsert_many([{"code": "AST-OLD", "name": "أصل اختباري", "depreciationInputMode": "rate"}])
            with self.assertRaisesRegex(ValueError, "بيانات الاستبعاد"):
                store.upsert_many([{"code": "AST-OLD", "name": "أصل اختباري", "status": "disposed"}])
            current = store.all()[0]
            self.assertEqual(current.get("depreciationInputMode", "years"), original.get("depreciationInputMode", "years"))
            self.assertEqual(current["status"], "active")
            store.close()

    def test_import_parser_classifies_existing_casefold_match_and_keeps_empty_updates_sparse(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "partial.xlsx"
            export_import_template(path)
            workbook = load_workbook(path)
            sheet = workbook["قالب الأصول"]
            sheet.cell(2, 1, "ast-existing")
            workbook.save(path)
            batch = parse_import_file(path, existing_codes={"AST-EXISTING"})
            self.assertEqual(batch["validCount"], 1, batch["issues"])
            self.assertEqual(batch["addedCount"], 0)
            self.assertEqual(batch["updatedCount"], 1)
            self.assertEqual(batch["assets"][0]["importAction"], "update")
            self.assertNotIn("name", batch["assets"][0])
            self.assertNotIn("purchaseCost", batch["assets"][0])

    def test_import_preview_rejects_invalid_merged_rate_and_disposal_states(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "partial.xlsx"
            existing = sample(id="existing", code="AST-OLD")
            for changed_fields, expected_message in (
                ({"depreciationInputMode": "rate"}, "المعدل السنوي"),
                ({"status": "مستبعد"}, "بيانات الاستبعاد"),
            ):
                export_import_template(path)
                workbook = load_workbook(path)
                self._write_template_row(workbook["قالب الأصول"], 2, {"code": "AST-OLD", **changed_fields})
                workbook.save(path)
                batch = parse_import_file(path, {"AST-OLD"}, existing_assets=[existing])
                self.assertEqual(batch["validCount"], 0)
                self.assertIn(expected_message, batch["issues"][0]["reason"])

    def test_delete_all_is_transactional_and_does_not_delete_shared_attachment_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = AssetStore(root / "store.db")
            attachments = root / "attachments"
            attachments.mkdir()
            shared_path = "attachments/" + "a" * 32 + ".pdf"
            unique_path = "attachments/" + "b" * 32 + ".pdf"
            shared_file, unique_file = root / shared_path, root / unique_path
            shared_file.write_bytes(b"shared")
            unique_file.write_bytes(b"unique")
            store.save(sample(id="first", code="AST-1", attachments=[{"path": shared_path, "name": "shared.pdf"}]))
            store.save(sample(id="second", code="AST-2", attachments=[{"path": shared_path, "name": "shared.pdf"}, {"path": unique_path, "name": "unique.pdf"}]))

            self.assertEqual(store.delete_all(), 2)
            self.assertEqual(store.all(), [])
            self.assertTrue(shared_file.exists())
            self.assertFalse(unique_file.exists())
            self.assertEqual(store.delete_all(), 0)
            store.close()

    def test_delete_all_never_deletes_an_out_of_app_attachment_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app_dir = root / "app-data"
            app_dir.mkdir()
            outside = root / "keep-this.pdf"
            outside.write_bytes(b"outside")
            store = AssetStore(app_dir / "store.db")
            import json
            payload = sample(id="unsafe", code="AST-UNSAFE", attachments=[{"path": str(outside), "name": "keep-this.pdf"}])
            store.conn.execute(
                "INSERT INTO assets(id,code,name,payload,updated_at,addition_order) VALUES(?,?,?,?,?,?)",
                (payload["id"], payload["code"], payload["name"], json.dumps(payload), "2024-01-01T00:00:00", 1),
            )
            store.conn.commit()
            self.assertEqual(store.delete_all(), 1)
            self.assertTrue(outside.exists())
            store.close()


if __name__ == "__main__":
    unittest.main()
