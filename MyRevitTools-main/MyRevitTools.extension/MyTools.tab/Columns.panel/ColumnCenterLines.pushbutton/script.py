# -*- coding: utf-8 -*-
from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc
active_view = doc.ActiveView

# 1. Ensure active view is a Plan View (Detail Lines can only be drawn cleanly on plan views here)
if active_view.ViewType not in (
    DB.ViewType.FloorPlan,
    DB.ViewType.EngineeringPlan,
    DB.ViewType.CeilingPlan,
    DB.ViewType.AreaPlan,
):
    forms.alert(
        "Please open a Plan view (Floor Plan, Structural Plan, or Ceiling Plan) before running this tool.",
        title="Column Center Lines",
        exitscript=True,
    )

# 2. Get selected Columns (both Structural Columns & Architectural Columns)
selection_ids = uidoc.Selection.GetElementIds()
column_categories = (
    int(DB.BuiltInCategory.OST_StructuralColumns),
    int(DB.BuiltInCategory.OST_Columns),
)

columns = []
if selection_ids:
    for el_id in selection_ids:
        el = doc.GetElement(el_id)
        if el and el.Category and el.Category.Id.IntegerValue in column_categories:
            columns.append(el)

if len(columns) < 2:
    forms.alert(
        "Please select at least 2 Columns before clicking this tool.",
        title="Column Center Lines",
        exitscript=True,
    )

# 3. Get the center XY point of each column projected onto the active view's plane
view_z = active_view.Origin.Z
if active_view.GenLevel:
    view_z = active_view.GenLevel.Elevation

def get_column_center(el):
    loc = el.Location
    if isinstance(loc, DB.LocationPoint):
        pt = loc.Point
        return DB.XYZ(pt.X, pt.Y, view_z)
    elif isinstance(loc, DB.LocationCurve):
        mid = loc.Curve.Evaluate(0.5, True)
        return DB.XYZ(mid.X, mid.Y, view_z)
    bb = el.get_BoundingBox(None)
    if bb:
        cx = (bb.Min.X + bb.Max.X) / 2.0
        cy = (bb.Min.Y + bb.Max.Y) / 2.0
        return DB.XYZ(cx, cy, view_z)
    return None

points = []
for col in columns:
    pt = get_column_center(col)
    if pt:
        points.append(pt)

if len(points) < 2:
    forms.alert("Could not read center points from the selected columns.", exitscript=True)

# 4. Ask user how they want the center lines connected
mode = forms.CommandSwitchWindow.show(
    [
        "Chain (Sort Left-to-Right, then Top-to-Bottom)",
        "Grid / Row & Column Lines (X & Y aligned)",
        "All-to-All (Connect every pair)",
    ],
    message="Select how to connect {} column centers:".format(len(points)),
)
if not mode:
    script.exit()

# Tolerance for grouping aligned columns (approx. 50mm in feet)
TOL_FT = 0.164

def build_segments(pts, selected_mode):
    segments = []
    if selected_mode.startswith("Chain"):
        # Sort Top-to-Bottom (Y desc), Left-to-Right (X asc)
        sorted_pts = sorted(pts, key=lambda p: (-round(p.Y, 1), round(p.X, 1)))
        for i in range(len(sorted_pts) - 1):
            segments.append((sorted_pts[i], sorted_pts[i + 1]))

    elif selected_mode.startswith("Grid"):
        # Connect adjacent columns sharing roughly the same Y (horizontal rows)
        rows = []
        for p in sorted(pts, key=lambda pt: pt.Y):
            placed = False
            for r in rows:
                if abs(p.Y - r[0].Y) <= TOL_FT:
                    r.append(p)
                    placed = True
                    break
            if not placed:
                rows.append([p])
        for r in rows:
            r_sorted = sorted(r, key=lambda pt: pt.X)
            for i in range(len(r_sorted) - 1):
                segments.append((r_sorted[i], r_sorted[i + 1]))

        # Connect adjacent columns sharing roughly the same X (vertical columns)
        cols = []
        for p in sorted(pts, key=lambda pt: pt.X):
            placed = False
            for c in cols:
                if abs(p.X - c[0].X) <= TOL_FT:
                    c.append(p)
                    placed = True
                    break
            if not placed:
                cols.append([p])
        for c in cols:
            c_sorted = sorted(c, key=lambda pt: pt.Y)
            for i in range(len(c_sorted) - 1):
                segments.append((c_sorted[i], c_sorted[i + 1]))

    else:
        # All-to-All pairs
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                segments.append((pts[i], pts[j]))

    return segments

segments = build_segments(points, mode)
if not segments:
    forms.alert(
        "No aligned column pairs found for this mode. Try 'Chain' or 'All-to-All'.",
        title="Column Center Lines",
        exitscript=True,
    )

# 5. Create Detail Lines inside a Transaction
created_count = 0
min_len = doc.Application.ShortCurveTolerance

with revit.Transaction("Create Column Center Detail Lines"):
    for p1, p2 in segments:
        if p1.DistanceTo(p2) > min_len:
            line = DB.Line.CreateBound(p1, p2)
            doc.Create.NewDetailCurve(active_view, line)
            created_count += 1

forms.alert(
    "Done! Created {} Detail Line(s) from column center to column center.".format(created_count),
    title="Column Center Lines",
)
