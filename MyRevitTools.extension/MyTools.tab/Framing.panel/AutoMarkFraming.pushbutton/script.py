# -*- coding: utf-8 -*-
from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

# 1. Get Structural Framing elements (selected first, otherwise active view)
selection_ids = uidoc.Selection.GetElementIds()
framing_elements = []

if selection_ids:
    for el_id in selection_ids:
        el = doc.GetElement(el_id)
        if el.Category and el.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_StructuralFraming):
            framing_elements.append(el)
    if not framing_elements:
        forms.alert("No Structural Framing elements found in your selection.", exitscript=True)
else:
    collector = (
        DB.FilteredElementCollector(doc, doc.ActiveView.Id)
        .OfCategory(DB.BuiltInCategory.OST_StructuralFraming)
        .WhereElementIsNotElementType()
    )
    framing_elements = list(collector)
    if not framing_elements:
        forms.alert("No Structural Framing elements found in the active view.", exitscript=True)

# 2. Ask user for prefix and starting number
prefix = forms.ask_for_string(
    default="B-",
    prompt="Enter mark prefix (e.g., B-, BM-, SB-):",
    title="Auto Mark Framing - Prefix"
)
if prefix is None:
    script.exit()

start_str = forms.ask_for_string(
    default="1",
    prompt="Enter starting number:",
    title="Auto Mark Framing - Start Number"
)
if not start_str or not start_str.isdigit():
    forms.alert("Please enter a valid whole number.", exitscript=True)
start_num = int(start_str)

# 3. Helper to get element sorting key (Level elevation -> Y descending -> X ascending)
def get_sort_key(el):
    # Get Reference Level elevation
    level_elev = 0.0
    lvl_param = el.get_Parameter(DB.BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)
    if lvl_param and lvl_param.AsElementId() != DB.ElementId.InvalidElementId:
        lvl = doc.GetElement(lvl_param.AsElementId())
        if lvl:
            level_elev = lvl.Elevation

    # Get midpoint of LocationCurve (or LocationPoint / BoundingBox)
    loc = el.Location
    x, y = 0.0, 0.0
    if isinstance(loc, DB.LocationCurve):
        mid = loc.Curve.Evaluate(0.5, True)
        x, y = mid.X, mid.Y
    elif isinstance(loc, DB.LocationPoint):
        x, y = loc.Point.X, loc.Point.Y
    else:
        bb = el.get_BoundingBox(None)
        if bb:
            x = (bb.Min.X + bb.Max.X) / 2.0
            y = (bb.Min.Y + bb.Max.Y) / 2.0

    # Round to avoid floating-point jitter on aligned beams
    return (round(level_elev, 2), -round(y, 1), round(x, 1))

framing_elements.sort(key=get_sort_key)

# 4. Write Mark parameter inside a Revit Transaction
updated_count = 0
with revit.Transaction("Auto Mark Structural Framing"):
    for idx, el in enumerate(framing_elements):
        mark_value = "{}{:03d}".format(prefix, start_num + idx)
        mark_param = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        if mark_param and not mark_param.IsReadOnly:
            mark_param.Set(mark_value)
            updated_count += 1

forms.alert("Done! Marked {} Structural Framing element(s).".format(updated_count), title="Auto Mark Framing")
