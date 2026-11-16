from datetime import date, timedelta

from app.residency.affiliations import ObservedAlliances


def test_future_membership_is_not_used_and_observed_departure_clears_membership():
    day = date(2026,1,1)
    facts = ObservedAlliances([(2100001,day,9900001),(2100001,day+timedelta(days=7),None),
                              (2100001,day+timedelta(days=14),9900002)],max_age_days=90)
    assert facts.at(2100001,day-timedelta(days=1)) is None
    assert facts.at(2100001,day+timedelta(days=6)) == 9900001
    assert facts.at(2100001,day+timedelta(days=8)) is None
    assert facts.at(2100001,day+timedelta(days=14)) == 9900002


def test_conflicting_same_day_affiliations_are_uncertain_and_old_observations_expire():
    day = date(2026,1,1)
    facts = ObservedAlliances([(2100001,day,9900001),(2100001,day,9900002),
                              (2100002,day,9900001)],max_age_days=90)
    assert facts.at(2100001,day) is None
    assert facts.at(2100002,day+timedelta(days=89)) == 9900001
    assert facts.at(2100002,day+timedelta(days=90)) is None


def test_finished_evaluations_do_not_leave_alliance_observations_in_a_global_cache():
    import gc
    import weakref
    day = date(2026,1,1)
    facts = ObservedAlliances([(2100001,day,9900001)],max_age_days=90)
    reference = weakref.ref(facts)
    assert facts.at(2100001,day) == 9900001
    del facts
    gc.collect()
    assert reference() is None
