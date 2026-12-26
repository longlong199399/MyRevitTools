# -*- coding: utf-8 -*-
from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc


class FramingRow(object):
    """Row item for the WPF DataGrid preview table."""
    def __init__(self, index, el, level_name, type_name, old_mark, new_mark):
        self.Index = index
        self.Element = el
        self.ElementId = str(el.Id)
        self.LevelName = level_name
        self.TypeName = type_name
        self.OldMark = old_mark
        self.NewMark = new_mark


def get_level_info(el):
    lvl_param = el.get_Parameter(DB.BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)
    if lvl_param and lvl_param.AsElementId() != DB.ElementId.InvalidElementId:
        lvl = doc.GetElement(lvl_param.AsElementId())
        if lvl:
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
    return ""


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


def get_framing_elements():
    selection_ids = uidoc.Selection.GetElementIds()
    elements = []
    if selection_ids:
        for el_id in selection_ids:
            el = doc.GetElement(el_id)
            if el and el.Category and el.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_StructuralFraming):
                elements.append(el)
        if not elements:
            forms.alert("No Structural Framing elements found in your selection.", exitscript=True)
        return elements, "selected"
    else:
        collector = (
            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            .OfCategory(DB.BuiltInCategory.OST_StructuralFraming)
            .WhereElementIsNotElementType()
        )
        elements = list(collector)
        if not elements:
            forms.alert("No Structural Framing elements found in the active view.", exitscript=True)
        return elements, "active view"


class AutoMarkWindow(forms.WPFWindow):
    def __init__(self, xaml_file, elements, source_label):
        forms.WPFWindow.__init__(self, xaml_file)
        self.raw_elements = elements
        self.applied = False
        self.rows = []
        self.txt_info.Text = "Found {} Structural Framing element(s) ({})".format(
            len(elements), source_label
        )
        self.update_preview()

    def on_option_changed(self, sender, e):
        if hasattr(self, "dg_preview"):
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

        # Build sortable metadata list
        items = []
        for el in self.raw_elements:
            lvl_name, lvl_elev = get_level_info(el)
            type_name = get_type_name(el)
            x, y = get_xy(el)
            mark_param = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            old_mark = mark_param.AsString() if (mark_param and mark_param.AsString()) else ""
            items.append((lvl_elev, lvl_name, type_name, x, y, el, old_mark))

        # Sort based on dropdown selection
        if sort_idx == 1:
            items.sort(key=lambda i: (round(i[0], 2), round(i[3], 1), -round(i[4], 1)))
        elif sort_idx == 2:
            items.sort(key=lambda i: (round(i[0], 2), i[2], -round(i[4], 1), round(i[3], 1)))
        else:
            items.sort(key=lambda i: (round(i[0], 2), -round(i[4], 1), round(i[3], 1)))

        # Generate preview rows
        self.rows = []
        level_counters = {}
        global_counter = start_num

        for idx, (lvl_elev, lvl_name, type_name, x, y, el, old_mark) in enumerate(items, 1):
            if reset_per_level:
                num = level_counters.get(lvl_name, start_num)
                level_counters[lvl_name] = num + 1
            else:
                num = global_counter
                global_counter += 1

            num_str = str(num).zfill(digits) if digits > 0 else str(num)
            new_mark = "{}{}{}".format(prefix, num_str, suffix)

            self.rows.append(FramingRow(idx, el, lvl_name, type_name, old_mark, new_mark))

        self.dg_preview.ItemsSource = self.rows

    def on_cancel(self, sender, e):
        self.applied = False
        self.Close()

    def on_apply(self, sender, e):
        self.applied = True
        self.Close()


# Run tool
framing_elements, source = get_framing_elements()
xaml_path = script.get_bundle_file("ui.xaml")
win = AutoMarkWindow(xaml_path, framing_elements, source)
win.ShowDialog()

if win.applied and win.rows:
    updated_count = 0
    with revit.Transaction("Auto Mark Structural Framing"):
        for row in win.rows:
            mark_param = row.Element.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            if mark_param and not mark_param.IsReadOnly:
                mark_param.Set(row.NewMark)
                updated_count += 1
    forms.alert(
        "Done! Updated Mark parameter for {} Structural Framing element(s).".format(updated_count),
        title="Auto Mark Framing"
    )
