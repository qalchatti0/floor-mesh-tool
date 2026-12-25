"""Part 2: the mesh edits, on a made-up floor. Every accepted edit is measured by the engine and breaks nothing."""
import pytest

from edits import align, merge, split
from edits.core import Refused, judge, measure, summary
from grid import element, floor, grid, node, on

XS, YS = [0, 300, 600, 900, 1200], [0, 300, 600, 900]


def plain(**kw):
    return on(floor(**kw))


def rows(mesh):
    return sorted({round(y, 2) for _, y in mesh.xy.values()})


def crooked(dy=20):
    m = grid(XS, YS)
    for x in (300, 900):
        u = node(m, x, 300)
        m.xy[u] = (x, 300 + dy)
    return m


@pytest.mark.parametrize("how", ["node", "window", "floor"])
def test_align_three_ways_of_picking(how):
    fl, m = plain(), crooked()
    kw = {"node": {"node": node(m, 0, 300)}, "window": {"window": (-10, 280, 1210, 330)}, "floor": {}}[how]
    got, now, was, _, skipped = align.apply(fl, m, axis="y", tol=30, **kw)
    assert skipped == []
    assert len({round(y, 2) for _, y in got.xy.values() if 250 < y < 350}) == 1
    assert now["broken"] == {}


def test_align_to_the_fixed_node_the_clicked_node_or_a_typed_value():
    fl = plain(cols=[(600, 300)])
    m = crooked()
    got = align.apply(fl, m, axis="y", tol=30, node=node(m, 0, 300))[0]
    assert rows(got) == YS                                              # the column is the fixed node
    fl = plain()
    at = node(m, 300, 320)
    got = align.apply(fl, m, axis="y", tol=30, node=node(m, 0, 300), target="node", at=at)[0]
    assert rows(got) == [0, 320, 600, 900]
    got = align.apply(fl, m, axis="y", tol=30, node=node(m, 0, 300), target="value", value=310)[0]
    assert rows(got) == [0, 310, 600, 900]


def test_two_fixed_nodes_at_different_y_the_free_ones_go_straight_between_them():
    m = grid(XS, YS)
    for x, y in ((0, 300), (300, 330), (600, 300), (900, 310), (1200, 324)):
        m.xy[node(m, x, 300)] = (x, y)
    fl = plain(cols=[(0, 300), (1200, 324)])
    got = align.apply(fl, m, axis="y", tol=40, node=node(m, 0, 300))[0]
    assert [round(got.xy[node(m, x, y)][1], 2) for x, y in ((300, 330), (600, 300), (900, 310))] == [306, 312, 318]


def test_align_shows_the_moves_first_and_refuses_an_edit_that_breaks_a_rule():
    fl = plain(cols=[(300, 320)])
    m = crooked()
    moves = align.plan(fl, m, axis="y", tol=30, node=node(m, 0, 300), target="value", value=300)
    assert moves and m.xy == crooked().xy                               # planning moves nothing
    assert all(u != node(m, 300, 320) for u, _, _ in moves)             # a column does not move
    small = grid([0, 560, 1120], [0, 300, 600])
    with pytest.raises(Refused, match="side|corner|element"):
        align.apply(plain(w=1120, h=600), small, axis="x", tol=600, node=node(small, 560, 300), target="value", value=20)
    with pytest.raises(Refused, match="nothing to move"):
        align.apply(fl, grid(XS, YS), axis="y", tol=5)


def test_fb005_a_row_that_breaks_a_rule_is_left_and_the_rest_move():
    m = grid(XS, [0, 300, 860, 1200])
    for x in (300, 900):
        m.xy[node(m, x, 300)] = (x, 320)
    m.xy[node(m, 0, 860)] = (0, 880)                    # a column holds it: the whole row up there would pass 565 in
    fl = plain(h=1200, cols=[(0, 880)])
    got, now, was, moves, skipped = align.apply(fl, m, axis="y", tol=30)
    assert [row for row, _ in skipped] == ["y 860"] and "565" in skipped[0][1]
    assert moves and all(abs(a[1] - 310) < 15 for _, a, _ in moves)
    assert len({round(y, 2) for _, y in got.xy.values() if 250 < y < 350}) == 1
    print("\nPASS FB005")


def side_of(m, i, x, y):
    """The side of element i whose middle is at x, y."""
    q = m.quads[i]
    for k in range(4):
        a, b = m.xy[q[k]], m.xy[q[(k + 1) % 4]]
        if abs((a[0] + b[0]) / 2 - x) < 1 and abs((a[1] + b[1]) / 2 - y) < 1:
            return q[k], q[(k + 1) % 4]
    raise AssertionError("no such side")


def test_split_runs_through_to_the_slab_edge():
    fl, m = plain(), grid(XS, YS)
    i = element(m, 450, 450)
    got, now, was = judge(fl, m, split.candidates(fl, m, i, side_of(m, i, 450, 300)))
    assert len(got.quads) == 12 + 3 and now["broken"] == {}
    assert summary(was, now)["elements"] == [12, 15]


def test_split_runs_through_to_an_opening():
    hole = [(300, 600), (600, 600), (600, 900), (300, 900)]
    fl = plain(hole=hole)
    m = grid(XS, YS, skip={(1, 2)})
    i = element(m, 450, 150)
    got, now, _ = judge(fl, m, split.candidates(fl, m, i, side_of(m, i, 450, 0)))
    assert len(got.quads) == 11 + 2 and now["broken"] == {}


def test_split_stops_in_the_next_element_beside_a_free_side():
    fl, m = plain(), grid(XS, YS)
    i = element(m, 450, 450)                 # the middle row: the elements above and below touch the slab edge
    got, now, _ = judge(fl, m, split.candidates(fl, m, i, side_of(m, i, 450, 300), mode="stop"))
    assert now["broken"].get("hanging", 0) == 0
    assert all(len(set(q)) == 4 for q in got.quads)


def test_split_cannot_stop_inside_the_slab():
    fl, m = on(floor(w=1500, h=1500)), grid([0, 300, 600, 900, 1200, 1500], [0, 300, 600, 900, 1200, 1500])
    i = element(m, 750, 750)
    with pytest.raises(Refused, match="slab edge or an opening"):
        split.candidates(fl, m, i, side_of(m, i, 750, 600), mode="stop")


def test_merge_takes_the_whole_line_out():
    fl, m = on(floor(w=1000)), grid([0, 250, 500, 750, 1000], YS)
    picked = [element(m, 125, 150), element(m, 375, 150)]
    got, now, was = judge(fl, m, merge.candidates(fl, m, picked))
    assert len(got.quads) == 9 and now["broken"] == {}                 # the line x = 250 from edge to edge
    assert summary(was, now)["elements"] == [12, 9]


def test_merge_past_the_side_limit_is_refused():
    fl, m = plain(), grid(XS, YS)
    with pytest.raises(Refused, match="565"):
        judge(fl, m, merge.candidates(fl, m, [element(m, 150, 150), element(m, 450, 150)]))


def test_merge_is_refused_where_a_column_or_a_wall_holds_the_line():
    m = grid(XS, YS)
    picked = [element(m, 150, 150), element(m, 450, 150)]
    for kw, word in (({"cols": [(300, 600)]}, "column"), ({"walls": [(300, 0, 300, 900)]}, "wall")):
        with pytest.raises(Refused, match=word):
            merge.candidates(plain(**kw), m, picked)
    with pytest.raises(Refused, match="side by side"):
        merge.candidates(plain(), m, [element(m, 150, 150), element(m, 750, 750)])


def test_merge_only_the_picked_elements_at_the_slab_edge():
    fl, m = on(floor(w=300, h=300)), grid([0, 300], [0, 150, 300])
    got, now, _ = judge(fl, m, merge.candidates(fl, m, [0, 1], mode="picked"))
    assert now["broken"] == {} and len(got.quads) == 1


def test_merge_only_the_picked_with_elements_behind_is_refused_where_it_would_bend_the_lines():
    """Re-shaping the neighbours with 4-sided elements leaves no convex filling (with inner nodes it bends lines over 45 deg)."""
    fl, m = on(floor(w=480, h=600)), grid([0, 160, 320, 480], [0, 300, 600])
    with pytest.raises(Refused, match="re-shaped"):
        judge(fl, m, merge.candidates(fl, m, [element(m, x, 150) for x in (80, 240, 400)], mode="picked"))


def test_merge_only_the_picked_two_with_neighbours_both_ends_is_refused():
    fl, m = on(floor(w=1500, h=1500)), grid([0, 300, 600, 900, 1200, 1500], [0, 300, 600, 900, 1200, 1500])
    with pytest.raises(Refused, match="slab edge or an opening"):
        judge(fl, m, merge.candidates(fl, m, [element(m, 750, 750), element(m, 750, 1050)], mode="picked"))


def test_a_line_stops_on_a_wall():
    """Only an engine that takes wall_stops does not count the node on the wall as hanging."""
    from app.engine import Params
    if not hasattr(Params(), "wall_stops"):
        pytest.skip("this engine has no wall_stops: it counts a node on a wall as hanging")
    fl = on(floor(walls=[(0, 600, 1200, 600)]), wall_stops=True)
    m = grid(XS, YS)
    i = element(m, 450, 150)
    got, now, _ = judge(fl, m, split.candidates(fl, m, i, side_of(m, i, 450, 0)))
    assert len(got.quads) == 12 + 2 and now["broken"].get("hanging", 0) == 0
