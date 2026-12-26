# -*- coding: utf-8 -*-
from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc

# Supported categories: (Display Name, BuiltInCategory, Default Prefix)
CATEGORIES = [
    ("All Supported Categories", None, "M-"),
    ("Structural Framing", DB.BuiltInCategory.OST_StructuralFraming, "B-"),
    ("Structural Columns", DB.BuiltInCategory.OST_StructuralColumns, "SC-"),
    ("Columns (Architectural)", DB.BuiltInCategory.OST_Columns, "C-"),
    ("Structural Foundations", DB.BuiltInCategory.OST_StructuralFoundation, "F-"),
    ("Walls", DB.BuiltInCategory.OST_Walls, "W-"),
    ("Floors", DB.BuiltInCategory.OST_Floors, "FL-"),
    ("Doors", DB.BuiltInCategory.OST_Doors, "D-"),
    ("Windows", DB.BuiltInCategory.OST_Windows, "WN-"),
    ("Pipes", DB.BuiltInCategory.OST_PipeCurves, "P-"),
    ("Ducts", DB.BuiltInCategory.OST_DuctCurves, "DT-"),
    ("Mechanical Equipment", DB.BuiltInCategory.OST_MechanicalEquipment, "ME-"),
    ("Electrical Equipment", DB.BuiltInCategory.OST_ElectricalEquipment, "EE-"),
    ("Plumbing Fixtures", DB.BuiltInCategory.OST_PlumbingFixtures, "PF-"),
]

SUPPORTED_CAT_IDS = set(int(bic) for _, bic, _ in CATEGORIES if bic is not None)


class MarkRow(object):
    """Row item for the WPF DataGrid preview table."""
    def __init__(self, index, el, cat_name, level_name, type_name, old_mark, new_mark):
        self.Index = index
        self.Element = el
        self.ElementId = str(el.Id)
        self.CategoryName = cat_name
        self.LevelName = level_name
        self.TypeName = type_name
        self.OldMark = old_mark
        self.NewMark = new_mark


def get_level_info(el):
    for bip in (
        DB.BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM,
        DB.BuiltInParameter.FAMILY_BASE_LEVEL_PARAM,
        DB.BuiltInParameter.LEVEL_PARAM,
        DB.BuiltInParameter.WALL_BASE_CONSTRAINT,
        DB.BuiltInParameter.FAMILY_LEVEL_PARAM,
        DB.BuiltInParameter.RBS_START_LEVEL_PARAM,
        DB.BuiltInParameter.SCHEDULE_LEVEL_PARAM,
    ):
        lvl_param = el.get_Parameter(bip)
        if lvl_param and lvl_param.AsElementId() != DB.ElementId.InvalidElementId:
            lvl = doc.GetElement(lvl_param.AsElementId())
            if lvl and hasattr(lvl, "Elevation"):
                return lvl.Name, lvl.Elevation
    if hasattr(el, "LevelId") and el.LevelId != DB.ElementId.InvalidElementId:
        lvl = doc.GetElement(el.LevelId)
        if lvl and hasattr(lvl, "Elevation"):
            return lvl.Name, lvl.Elevation
    return "No Level", 0.0


def get_type_name(el):
    sym = doc.GetElement(el.GetTypeId())
    if sym:
        fam_param = sym.get_Parameter(DB.BuiltInParameter.SYMBOL_FAMILY_NAME_PARAM)
        type_param = sym.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        fam = fam_param.AsString() if fam_param else ""
        tname = type_param.AsString() if type_param else ""
        if fam and tname:
            return "{} : {}".format(fam, tname)
        return tname or fam
    return el.Name if hasattr(el, "Name") else ""


def get_xy(el):
    loc = el.Location
    if isinstance(loc, DB.LocationCurve):
        mid = loc.Curve.Evaluate(0.5, True)
        return mid.X, mid.Y
    elif isinstance(loc, DB.LocationPoint):
        return loc.Point.X, loc.Point.Y
    bb = el.get_BoundingBox(None)
    if bb:
        return (bb.Min.X + bb.Max.X) / 2.0, (bb.Min.Y + bb.Max.Y) / 2.0
    return 0.0, 0.0


def collect_elements(bic, scope_idx):
    selection_ids = uidoc.Selection.GetElementIds()
    use_selection = (scope_idx == 1) or (scope_idx == 0 and len(selection_ids) > 0)

    elements = []
    if use_selection:
        for el_id in selection_ids:
            el = doc.GetElement(el_id)
            if not el or not el.Category:
                continue
            cat_id_int = el.Category.Id.IntegerValue
            if bic is None:
                if cat_id_int in SUPPORTED_CAT_IDS:
                    elements.append(el)
            elif cat_id_int == int(bic):
                elements.append(el)
        source_label = "selected"
    else:
        if scope_idx == 2:
            collector = DB.FilteredElementCollector(doc)
            source_label = "entire project"
        else:
            collector = DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            source_label = "active view"

        if bic is not None:
            collector = collector.OfCategory(bic).WhereElementIsNotElementType()
            elements = list(collector)
        else:
            from System.Collections.Generic import List
            bic_list = List[DB.BuiltInCategory]([b for _, b, _ in CATEGORIES if b is not None])
            cat_filter = DB.ElementMulticategoryFilter(bic_list)
            collector = collector.WherePasses(cat_filter).WhereElementIsNotElementType()
            elements = list(collector)

    return elements, source_label


class AutoMarkWindow(forms.WPFWindow):
    def __init__(self, xaml_file):
        self._loading = True
        self.applied = False
        self.rows = []
        self.raw_elements = []

        forms.WPFWindow.__init__(self, xaml_file)

        # Populate category dropdown
        for name, _, _ in CATEGORIES:
            self.cb_category.Items.Add(name)

        # Set default Scope and Sort safely in Python (not XAML)
        self.cb_scope.SelectedIndex = 0
        self.cb_sort.SelectedIndex = 0

        # Smart default: match user's current selection if possible
        sel_ids = uidoc.Selection.GetElementIds()
        default_idx = 1  # Structural Framing
        if sel_ids:
            first_el = doc.GetElement(sel_ids[0])
            if first_el and first_el.Category:
                first_cat_id = first_el.Category.Id.IntegerValue
                for idx, (_, bic, _) in enumerate(CATEGORIES):
                    if bic is not None and int(bic) == first_cat_id:
                        default_idx = idx
                        break

        self.cb_category.SelectedIndex = default_idx
        self.tb_prefix.Text = CATEGORIES[default_idx][2]
        self._loading = False
        self.reload_elements()

    def on_category_changed(self, sender, e):
        if getattr(self, "_loading", True) or not hasattr(self, "dg_preview"):
            return
        cat_idx = self.cb_category.SelectedIndex
        if 0 <= cat_idx < len(CATEGORIES):
            if sender == self.cb_category:
                self.tb_prefix.Text = CATEGORIES[cat_idx][2]
        self.reload_elements()

    def on_option_changed(self, sender, e):
        if getattr(self, "_loading", True) or not hasattr(self, "dg_preview"):
            return
        self.update_preview()

    def reload_elements(self):
        cat_idx = self.cb_category.SelectedIndex
        if cat_idx < 0:
            return
        cat_name, bic, _ = CATEGORIES[cat_idx]
        scope_idx = self.cb_scope.SelectedIndex
        self.raw_elements, source_label = collect_elements(bic, scope_idx)
        self.txt_info.Text = "Found {} element(s) in '{}' ({})".format(
            len(self.raw_elements), cat_name, source_label
        )
        self.update_preview()

    def update_preview(self):
        prefix = self.tb_prefix.Text or ""
        suffix = self.tb_suffix.Text or ""

        try:
            start_num = int(self.tb_start.Text.strip())
        except Exception:
            start_num = 1

        try:
            digits = int(self.tb_digits.Text.strip())
            if digits < 0:
                digits = 0
        except Exception:
            digits = 0

        sort_idx = self.cb_sort.SelectedIndex
        reset_per_level = bool(self.chk_reset_level.IsChecked)

        items = []
        for el in self.raw_elements:
            cat_name = el.Category.Name if el.Category else ""
            lvl_name, lvl_elev = get_level_info(el)
            type_name = get_type_name(el)
            x, y = get_xy(el)
            mark_param = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            old_mark = mark_param.AsString() if (mark_param and mark_param.AsString()) else ""
            items.append((lvl_elev, lvl_name, cat_name, type_name, x, y, el, old_mark))

        # Sort based on dropdown
        if sort_idx == 1:
            items.sort(key=lambda i: (round(i[0], 2), round(i[4], 1), -round(i[5], 1)))
        elif sort_idx == 2:
            items.sort(key=lambda i: (round(i[0], 2), i[3], -round(i[5], 1), round(i[4], 1)))
        else:
            items.sort(key=lambda i: (round(i[0], 2), -round(i[5], 1), round(i[4], 1)))

        self.rows = []
        level_counters = {}
        global_counter = start_num

        for idx, (lvl_elev, lvl_name, cat_name, type_name, x, y, el, old_mark) in enumerate(items, 1):
            if reset_per_level:
                num = level_counters.get(lvl_name, start_num)
                level_counters[lvl_name] = num + 1
            else:
                num = global_counter
                global_counter += 1

            num_str = str(num).zfill(digits) if digits > 0 else str(num)
            new_mark = "{}{}{}".format(prefix, num_str, suffix)

            self.rows.append(MarkRow(idx, el, cat_name, lvl_name, type_name, old_mark, new_mark))

        self.dg_preview.ItemsSource = self.rows

    def on_cancel(self, sender, e):
        self.applied = False
        self.Close()

    def on_apply(self, sender, e):
        self.applied = True
        self.Close()


# Run tool
xaml_path = script.get_bundle_file("ui.xaml")
win = AutoMarkWindow(xaml_path)
win.ShowDialog()

if win.applied and win.rows:
    updated_count = 0
    with revit.Transaction("Auto Mark Elements"):
        for row in win.rows:
            mark_param = row.Element.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            if mark_param and not mark_param.IsReadOnly:
                mark_param.Set(row.NewMark)
                updated_count += 1
    forms.alert(
        "Done! Updated Mark parameter for {} element(s).".format(updated_count),
        title="Auto Mark",
    )
