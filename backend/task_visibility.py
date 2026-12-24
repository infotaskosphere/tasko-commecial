"""Which tasks a login sees, across the companies of one licensee.

A firm may keep several companies, and a staff member can sit under one while
the task for them is saved under another. A person's own task must never be
hidden by that. ``companies`` is the filter from ``score_card.licensee_scope``.
"""


def task_query(user, companies: dict, shared_with=(), team_ids=(), everything: bool = False) -> dict:
    own_company = str(user.company_id)
    query = {"company_id": companies.get("company_id", own_company)}
    if everything:
        return query
    clauses = [{"assigned_to": user.id}, {"sub_assignees": user.id}, {"created_by": user.id}]
    if shared_with:  # people an admin explicitly let this login see
        clauses += [{"assigned_to": {"$in": list(shared_with)}}, {"created_by": {"$in": list(shared_with)}}]
    if team_ids:  # a manager's department team, within the manager's own company
        clauses += [{"assigned_to": {"$in": list(team_ids)}, "company_id": own_company},
                    {"created_by": {"$in": list(team_ids)}, "company_id": own_company}]
    query["$or"] = clauses
    return query
