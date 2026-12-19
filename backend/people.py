"""People analytics: org chart, salary bands, hiring trends and a what-if planner.

Every function here takes a plain list of employee dicts (as stored in the
``employees`` table), so it can be tested without a database.
"""

import math
from collections import defaultdict
from datetime import date

from .db import ValidationError

# Salaries outside these compa-ratios (salary / band median) are flagged.
LOW_COMPA = 0.85
HIGH_COMPA = 1.15


def _name(person):
    return f"{person['first_name']} {person['last_name']}"


def _quantile(sorted_values, q):
    """Linear-interpolated quantile, the same method as numpy's default."""
    if not sorted_values:
        return None
    pos = (len(sorted_values) - 1) * q
    low = int(pos)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


# ---------------------------------------------------------------------- org chart

def org_chart(employees):
    """Build the reporting tree.

    Returns the root nodes (people with no manager) with nested ``reports``,
    and a summary: managers, average span of control, depth of the tree.
    """
    by_id = {e["id"]: e for e in employees}
    children = defaultdict(list)
    roots = []
    for e in sorted(employees, key=lambda e: (e["first_name"], e["last_name"])):
        boss = e.get("manager_id")
        if boss in by_id and boss != e["id"]:
            children[boss].append(e["id"])
        else:
            roots.append(e["id"])

    depth_reached = 0
    visited = set()

    def build(person_id, level):
        nonlocal depth_reached
        visited.add(person_id)
        depth_reached = max(depth_reached, level)
        person = by_id[person_id]
        reports = [build(c, level + 1) for c in children[person_id] if c not in visited]
        return {
            "id": person_id,
            "name": _name(person),
            "role": person["role"],
            "department": person["department"],
            "salary": person["salary"],
            "level": level,
            "direct_reports": len(reports),
            "team_size": sum(1 + r["team_size"] for r in reports),
            "team_payroll": round(sum(r["salary"] + r["team_payroll"] for r in reports), 2),
            "reports": reports,
        }

    tree = [build(r, 1) for r in roots]
    # A loop in the data (A manages B manages A) leaves people unreached; show
    # them at the top level instead of hiding them.
    for e in employees:
        if e["id"] not in visited:
            tree.append(build(e["id"], 1))

    spans = [len(v) for v in children.values() if v]
    return {
        "tree": tree,
        "summary": {
            "people": len(employees),
            "managers": len(spans),
            "avg_span": round(sum(spans) / len(spans), 1) if spans else 0,
            "max_span": max(spans, default=0),
            "levels": depth_reached,
        },
    }


# ---------------------------------------------------------------------- salary bands

def salary_bands(employees, group_by="department"):
    """Salary spread per department (or role / project) and who sits outside it."""
    if group_by not in ("department", "role", "project"):
        raise ValidationError("'group_by' must be department, role or project")
    groups = defaultdict(list)
    for e in employees:
        groups[e[group_by] or "Unassigned"].append(e)

    bands = []
    for name, people in groups.items():
        salaries = sorted(p["salary"] for p in people)
        median = _quantile(salaries, 0.5)
        members = []
        for p in sorted(people, key=lambda p: p["salary"]):
            compa = round(p["salary"] / median, 2) if median else None
            flag = ""
            if compa is not None and len(people) > 1:
                flag = "below" if compa < LOW_COMPA else "above" if compa > HIGH_COMPA else ""
            members.append({"id": p["id"], "name": _name(p), "role": p["role"],
                            "salary": p["salary"], "compa_ratio": compa, "flag": flag})
        bands.append({
            "group": name,
            "count": len(people),
            "min": salaries[0],
            "q1": round(_quantile(salaries, 0.25), 2),
            "median": round(median, 2),
            "q3": round(_quantile(salaries, 0.75), 2),
            "max": salaries[-1],
            "mean": round(sum(salaries) / len(salaries), 2),
            "payroll": round(sum(salaries), 2),
            "members": members,
        })
    bands.sort(key=lambda b: -b["median"])
    flagged = [dict(m, group=b["group"]) for b in bands for m in b["members"] if m["flag"]]
    everyone = sorted(e["salary"] for e in employees)
    overall = {
        "min": everyone[0] if everyone else 0,
        "max": everyone[-1] if everyone else 0,
        "median": round(_quantile(everyone, 0.5), 2) if everyone else 0,
    }
    return {"group_by": group_by, "bands": bands, "flagged": flagged, "overall": overall,
            "thresholds": {"low": LOW_COMPA, "high": HIGH_COMPA}}


# ---------------------------------------------------------------------- hiring trends

def hiring_trends(employees, today=None):
    """Hires per year (split by department), headcount over time and tenure.

    Only current employees are stored, so headcount counts the people still
    here by the year they joined; it is not a record of past leavers.
    """
    today = today or date.today()
    if not employees:
        return {"years": [], "departments": [], "by_year": [], "tenure": {}}
    departments = sorted({e["department"] for e in employees})
    hires = defaultdict(lambda: defaultdict(int))
    pay = defaultdict(list)
    for e in employees:
        year = int(e["hire_date"][:4])
        hires[year][e["department"]] += 1
        pay[year].append(e["salary"])

    years = list(range(min(hires), max(max(hires), today.year) + 1))
    by_year, running = [], 0
    for year in years:
        count = sum(hires[year].values())
        running += count
        by_year.append({
            "year": year,
            "hires": count,
            "headcount": running,
            "by_department": {d: hires[year].get(d, 0) for d in departments},
            "avg_salary_of_hires": round(sum(pay[year]) / len(pay[year]), 2) if pay[year] else None,
        })

    tenures = sorted((today - date.fromisoformat(e["hire_date"])).days / 365.25
                     for e in employees)
    tenure_by_dept = defaultdict(list)
    for e in employees:
        tenure_by_dept[e["department"]].append(
            (today - date.fromisoformat(e["hire_date"])).days / 365.25)
    return {
        "years": years,
        "departments": departments,
        "by_year": by_year,
        "tenure": {
            "average": round(sum(tenures) / len(tenures), 1),
            "median": round(_quantile(tenures, 0.5), 1),
            "newest": round(tenures[0], 1),
            "longest": round(tenures[-1], 1),
            "by_department": {d: round(sum(v) / len(v), 1) for d, v in sorted(tenure_by_dept.items())},
        },
    }


# ---------------------------------------------------------------------- what-if planner

def _number(value, field, low, high):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{field}' must be a number") from None
    if not low <= value <= high:
        raise ValidationError(f"'{field}' must be between {low:,.0f} and {high:,.0f}")
    return value


def plan_headcount(employees, scenario):
    """Project headcount and payroll after raises and new hires.

    ``scenario``::

        {"raise_pct": 4,                       # everyone's raise, percent
         "budget": 1250000,                    # optional yearly payroll budget
         "hires": {"Engineering": {"count": 2, "salary": 75000}, ...},
         "departures": {"Content": 1}}         # optional people leaving

    Salaries of new hires default to the department's current median, and
    leavers are assumed to earn the department's average.
    """
    if not isinstance(scenario, dict):
        raise ValidationError("Send the scenario as a JSON object")
    raise_pct = _number(scenario.get("raise_pct", 0) or 0, "raise_pct", -50, 100)
    budget = scenario.get("budget")
    budget = None if budget in (None, "") else _number(budget, "budget", 0, 10_000_000_000)
    hires = scenario.get("hires") or {}
    departures = scenario.get("departures") or {}
    if not isinstance(hires, dict) or not isinstance(departures, dict):
        raise ValidationError("'hires' and 'departures' must be objects keyed by department")

    groups = defaultdict(list)
    for e in employees:
        groups[e["department"]].append(e["salary"])
    for dept in list(hires) + list(departures):
        if not isinstance(dept, str) or not dept.strip() or len(dept) > 60:
            raise ValidationError("Department names must be 1-60 characters")
        groups.setdefault(dept, [])

    factor = 1 + raise_pct / 100
    rows = []
    for dept in sorted(groups):
        salaries = sorted(groups[dept])
        now_count, now_payroll = len(salaries), sum(salaries)
        hire = hires.get(dept) or {}
        if not isinstance(hire, dict):
            raise ValidationError(f"Hires for {dept} must look like {{\"count\": 2, \"salary\": 70000}}")
        hire_count = int(_number(hire.get("count", 0) or 0, f"hires for {dept}", 0, 1000))
        default_salary = _quantile(salaries, 0.5) or 0
        hire_salary = hire.get("salary")
        hire_salary = default_salary if hire_salary in (None, "") else _number(
            hire_salary, f"salary for {dept}", 0, 100_000_000)
        if hire_count and not hire_salary:
            raise ValidationError(f"Give a salary for new hires in {dept}")
        leave_count = int(_number(departures.get(dept, 0) or 0, f"departures for {dept}", 0, 1000))
        leave_count = min(leave_count, now_count)
        avg = now_payroll / now_count if now_count else 0

        new_count = now_count - leave_count + hire_count
        staying_payroll = now_payroll - avg * leave_count
        new_payroll = staying_payroll * factor + hire_salary * hire_count
        rows.append({
            "department": dept,
            "headcount": now_count,
            "payroll": round(now_payroll, 2),
            "hires": hire_count,
            "hire_salary": round(hire_salary, 2),
            "departures": leave_count,
            "new_headcount": new_count,
            "new_payroll": round(new_payroll, 2),
            "change": round(new_payroll - now_payroll, 2),
            "cost_of_raise": round(staying_payroll * (factor - 1), 2),
        })

    now_total = sum(r["payroll"] for r in rows)
    new_total = sum(r["new_payroll"] for r in rows)
    totals = {
        "headcount": sum(r["headcount"] for r in rows),
        "new_headcount": sum(r["new_headcount"] for r in rows),
        "payroll": round(now_total, 2),
        "new_payroll": round(new_total, 2),
        "change": round(new_total - now_total, 2),
        "change_pct": round((new_total - now_total) / now_total * 100, 2) if now_total else None,
        "cost_of_raise": round(sum(r["cost_of_raise"] for r in rows), 2),
        "cost_of_hires": round(sum(r["hire_salary"] * r["hires"] for r in rows), 2),
    }
    result = {"raise_pct": raise_pct, "departments": rows, "totals": totals, "budget": None}
    if budget is not None:
        headroom = budget - new_total
        hired = sum(r["hires"] for r in rows)
        if hired:
            avg_hire = totals["cost_of_hires"] / hired
        else:
            avg_hire = new_total / totals["new_headcount"] if totals["new_headcount"] else 0
        result["budget"] = {
            "amount": budget,
            "headroom": round(headroom, 2),
            "within": headroom >= 0,
            "used_pct": round(new_total / budget * 100, 1) if budget else None,
            # With money left over: how many more people at the average new-hire
            # salary would fit. Over budget: how many fewer would be needed.
            "reference_salary": round(avg_hire, 2),
            "hires_that_fit": int(headroom // avg_hire) if avg_hire and headroom >= 0 else 0,
            "cuts_needed": math.ceil(-headroom / avg_hire) if avg_hire and headroom < 0 else 0,
        }
    return result
