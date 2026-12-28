"""Join reviewed source units to measured stages using explicit bindings."""
import hashlib
if __package__:
    from .retrieve import search
else:
    from retrieve import search


def rank(report, audit, rows, budget, previous=(), objective="wall_s", attempts=None):
    stages = {s["name"]: s for s in report["stages"]}
    queue, missing = [], []
    for unit, item in audit["opportunities"].items():
        stage = stages.get(item.get("stage"))
        if not stage:
            missing.append(unit)
            continue
        query = " ".join([unit, stage["name"], item["logic"], item["flow"], item["reason"], item["change"]])
        found = search(rows, query, limit=3)
        key = hashlib.sha256((unit+"\n"+item["change"]).encode()).hexdigest()
        cost = item.get("pilot_cost", 1)
        if type(cost) is not int or cost <= 0:
            raise ValueError("pilot_cost must be an integer >= 1")
        old = [r for r in previous if r.get("hypothesis_id") == key]
        exposure = stage["costs"].get(objective)
        route = "pilot"
        if old:
            route = "revisit_with_new_evidence"
        elif not stage["usable"] or not exposure:
            route = "measure_overlap_or_repeat"
        queue.append(dict(unit=unit, hypothesis_id=key, stage=stage["name"], change=item["change"],
                          reason=item["reason"], invariants=item["invariants"], test=item["test"],
                          observed_exclusive_s=stage["exclusive_s"], pilot_cost=cost,
                          observed_cost=exposure, objective=objective,
                          next_action=route, retrieval=found))
    queue.sort(key=lambda x: (x["next_action"] != "pilot", -(x["observed_cost"] or 0)/x["pilot_cost"], x["unit"]))
    for proposal in queue:
        if proposal["next_action"] == "pilot":
            if attempts == 0:
                proposal["next_action"] = "outside_budget"
            elif proposal["pilot_cost"] <= budget:
                if attempts is not None:
                    attempts -= 1
                budget -= proposal["pilot_cost"]
            else:
                proposal["next_action"] = "outside_budget"
    return dict(candidates=queue, needs_stage_binding=missing, remaining_cost_units=budget,
                next_step=("test" if any(x["next_action"] == "pilot" for x in queue)
                           else "obtain_evidence_or_change_route"), auto_accept=False)
