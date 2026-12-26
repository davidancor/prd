"""Where level 0 puts its nodes, and the path and label position of each arrow, in one coordinate system.

Words used here. A gap is the space to the right of a column, and gap n lies right of column n. A lane is one vertical line
inside a gap. A run is the long horizontal stretch above or below all nodes. A slot is one end, or the bend, of one arrow.

plan(bands, labels, arrows) returns the box of every node and column title, and for each arrow the sides it leaves and
enters, the waypoints of a path made of horizontal and vertical segments, and the ratio along the path where its label sits.

No path crosses a node. A path leaves a node, runs in a lane of the gap beside it, and either ends at the other node or, when
the other node is more than one column away, runs along a lane above or below all nodes and comes down a lane of the gap
beside the other node. Every lane holds one path at a time, so two arrows never share a line.
"""
import collections
import math
import types

import diagram_geometry as G

LANE, ROW_GAP, TOP, TITLE_HEIGHT = 16, 60, 70, 40
BAND_GAP, INNER_GAP, EDGE_GAP, RUN_GAP, FRAME_TOP = 260, 50, 120, 30, 50
TEXT_PADDING, PAGE_MARGIN = 40, 40
ANCHOR_START, ANCHOR_SPAN = 0.15, 0.7
SIZES = types.MappingProxyType({"ellipse": (320, 110), "rect": (240, 64), "cylinder": (220, 90)})
RATIOS = tuple(step / 80 for step in range(4, 77))
OUT = math.inf

SOURCE, TARGET, BEND = 0, 1, 2

Node = collections.namedtuple("Node", "shape first_column last_column y height")
Ends = collections.namedtuple("Ends", "source_side target_side source_gap target_gap")
Slot = collections.namedtuple("Slot", "arrow part")
Columns = collections.namedtuple("Columns", "nodes widths owner")


def node_width(shape, label):
    """A rectangle wraps its text. An ellipse or a cylinder draws it on one line, so its width follows the label."""
    width = SIZES[shape][0]
    return width if shape == "rect" else max(width, math.ceil(G.NODE_CHAR_PX * len(label)) + TEXT_PADDING)


def arrow_ends(source, target):
    """The side of the source that the arrow leaves, the side of the target that it enters, and the gap beside each."""
    if target.first_column > source.last_column:
        return Ends("right", "left", source.last_column, target.first_column - 1)
    if target.last_column < source.first_column:
        return Ends("left", "right", source.first_column - 1, target.last_column)
    return Ends("right", "right", source.last_column, target.last_column)


def pack(items):
    """Lane number of each (key, low, high) item. Items share a lane only when they are LANE apart. Returns ({key: lane}, lanes)."""
    lane_ends, lane = [], {}
    for key, low, high in sorted(items, key=lambda item: (item[1], item[2])):
        free = next((number for number, end in enumerate(lane_ends) if end + LANE <= low), len(lane_ends))
        lane_ends[free:free + 1] = [high]
        lane[key] = free
    return lane, len(lane_ends)


def layout_columns(bands, labels):
    """Columns(nodes, widths, owner): a Node per id and per band title, the width of each column, and the band title of each column."""
    nodes, widths, owner = {}, [], []
    for title, shape, ids, per_column in bands:
        first = len(widths)
        for members in split_into_columns(ids, per_column):
            widths.append(max(node_width(shape, labels[member]) for member in members))
            owner.append(title)
            nodes.update(stack_column(members, shape, len(widths) - 1))
        nodes[title] = Node("rect", first, len(widths) - 1, TOP, TITLE_HEIGHT)
    return Columns(nodes, widths, owner)


def split_into_columns(ids, per_column):
    """The ids cut into the fewest columns of at most per_column, each as even as the cut allows."""
    count = -(-len(ids) // per_column)
    rows = -(-len(ids) // count)
    return [ids[column * rows:(column + 1) * rows] for column in range(count)]


def stack_column(members, shape, column):
    """A Node for each member, one above the next in the column."""
    height = SIZES[shape][1]
    return {member: Node(shape, column, column, 2 * TOP + row * (height + ROW_GAP), height) for row, member in enumerate(members)}


def center_y(node):
    return node.y + node.height / 2


def attachments(arrows, ends):
    """Yields (node id, side, id of the node at the other end, Slot) for both ends of every arrow."""
    for index, (source, target, _) in enumerate(arrows):
        yield source, ends[index].source_side, target, Slot(index, SOURCE)
        yield target, ends[index].target_side, source, Slot(index, TARGET)


def anchors(nodes, arrows, ends):
    """{Slot: y} on the side of each node, ordered along the side by the height of the node at the other end."""
    crowd = {}
    for node_id, side, other, slot in attachments(arrows, ends):
        crowd.setdefault((node_id, side), []).append((center_y(nodes[other]), slot))
    spots = {}
    for (node_id, _), listed in crowd.items():
        for rank, (_, slot) in enumerate(sorted(listed)):
            spots[slot] = spread_height(nodes[node_id], rank, len(listed))
    return spots


def spread_height(node, rank, count):
    """The height of the rank-th of count ends on one side of a node: the middle when alone, else spread over its height."""
    share = 0.5 if count == 1 else ANCHOR_START + ANCHOR_SPAN * rank / (count - 1)
    return node.y + node.height * share


Wiring = collections.namedtuple("Wiring", "arrows ends anchor_y run_side")
GapLanes = collections.namedtuple("GapLanes", "lane count")
Gaps = collections.namedtuple("Gaps", "left start width lane_count lane")


def is_inner_gap(owner, gap):
    """True when both columns beside the gap belong to one band."""
    return gap + 1 < len(owner) and owner[gap] == owner[gap + 1]


def wire_arrows(columns, arrows):
    """Wiring(arrows, ends, anchor_y, run_side): the sides and gaps of each arrow, the height of each end, and the side of the run of each long arrow."""
    ends = [arrow_ends(columns.nodes[source], columns.nodes[target]) for source, target, _ in arrows]
    anchor_y = anchors(columns.nodes, arrows, ends)
    return Wiring(arrows, ends, anchor_y, run_sides(columns, ends, anchor_y))


def run_sides(columns, ends, anchor_y):
    """{arrow index: "top" or "bottom"} for each arrow whose ends lie in different gaps. A run stays below the nodes when it
    touches an inner gap or when the arrow lies in the lower half of the drawing."""
    middle = sum(center_y(node) for node in columns.nodes.values()) / len(columns.nodes)
    sides = {}
    for index, arrow_end in enumerate(ends):
        if arrow_end.source_gap != arrow_end.target_gap:
            inner = is_inner_gap(columns.owner, arrow_end.source_gap) or is_inner_gap(columns.owner, arrow_end.target_gap)
            lower = (anchor_y[Slot(index, SOURCE)] + anchor_y[Slot(index, TARGET)]) / 2 > middle
            sides[index] = "bottom" if inner or lower else "top"
    return sides


def items_in_gap(gap, index, wiring):
    """The (Slot, low, high) lane claims that arrow index makes in the gap. A claim is the span of heights the line covers."""
    arrow_end = wiring.ends[index]
    if arrow_end.source_gap == arrow_end.target_gap:
        if arrow_end.source_gap != gap:
            return []
        heights = (wiring.anchor_y[Slot(index, SOURCE)], wiring.anchor_y[Slot(index, TARGET)])
        return [(Slot(index, BEND), min(heights), max(heights))]
    claims = []
    for part, end_gap in ((SOURCE, arrow_end.source_gap), (TARGET, arrow_end.target_gap)):
        if end_gap == gap:
            height = wiring.anchor_y[Slot(index, part)]
            on_top = wiring.run_side[index] == "top"
            claims.append((Slot(index, part), -OUT if on_top else height, height if on_top else OUT))
    return claims


def assign_gap_lanes(columns, wiring):
    """GapLanes(lane, count): the lane of every Slot, and how many lanes each gap needs."""
    lane, count = {}, []
    for gap in range(len(columns.widths)):
        items = [claim for index in range(len(wiring.ends)) for claim in items_in_gap(gap, index, wiring)]
        gap_lane, gap_count = pack(items)
        lane.update(gap_lane)
        count.append(gap_count)
    return GapLanes(lane, count)


def widest_label(gap, wiring):
    """The width of the widest label among the arrows that end in the gap, or 0."""
    return max([G.label_size(text)[0] for (_, _, text), arrow_end in zip(wiring.arrows, wiring.ends)
                if gap in (arrow_end.source_gap, arrow_end.target_gap)], default=0)


def gap_spacing(owner, gap):
    """The width a gap keeps with no arrow in it."""
    if is_inner_gap(owner, gap):
        return INNER_GAP
    return BAND_GAP if gap + 1 < len(owner) else EDGE_GAP


def gap_width(spacing, lane_count, label_width):
    return max(spacing, (lane_count + 1) * LANE, label_width + 2 * LANE)


def space_gaps(columns, wiring, gap_lanes):
    """Gaps(left, start, width, lane_count, lane): the x where each column begins, the x where its gap begins, and the gap widths."""
    width = [gap_width(gap_spacing(columns.owner, gap), gap_lanes.count[gap], widest_label(gap, wiring)) for gap in range(len(columns.widths))]
    left, start, x = [], [], 0
    for column_width, gap in zip(columns.widths, width):
        left.append(x)
        start.append(x + column_width)
        x += column_width + gap
    return Gaps(left, start, width, gap_lanes.count, gap_lanes.lane)


def lane_x(gaps, gap, slot):
    """The x of the lane that a Slot owns inside a gap: the lanes divide the gap evenly."""
    return gaps.start[gap] + (gaps.lane[slot] + 1) * gaps.width[gap] / (gaps.lane_count[gap] + 1)


Runs = collections.namedtuple("Runs", "side lane count shift bottom")
Geometry = collections.namedtuple("Geometry", "nodes boxes wiring gaps runs")


def pack_runs(gaps, wiring):
    """({arrow index: lane}, {"top" or "bottom": lanes}). Two runs of one side share a lane only when their x spans are LANE apart."""
    spans = {"top": [], "bottom": []}
    for index, side in wiring.run_side.items():
        ends = wiring.ends[index]
        x_source = lane_x(gaps, ends.source_gap, Slot(index, SOURCE))
        x_target = lane_x(gaps, ends.target_gap, Slot(index, TARGET))
        spans[side].append((index, min(x_source, x_target), max(x_source, x_target)))
    lane, count = {}, {}
    for side, items in spans.items():
        side_lane, count[side] = pack(items)
        lane.update(side_lane)
    return lane, count


def place_runs(columns, gaps, wiring):
    """Runs(side, lane, count, shift, bottom). shift moves everything down so that the top runs fit under the frame edge."""
    lane, count = pack_runs(gaps, wiring)
    top_edge = TOP - RUN_GAP - (count["top"] - 1) * LANE
    shift = max(0, FRAME_TOP - top_edge) if count["top"] else 0
    bottom = max(node.y + node.height for node in columns.nodes.values()) + shift
    return Runs(wiring.run_side, lane, count, shift, bottom)


def run_y(runs, index):
    """The height of the run of arrow index: lane 0 is nearest the nodes."""
    if runs.side[index] == "top":
        return TOP + runs.shift - RUN_GAP - runs.lane[index] * LANE
    return runs.bottom + RUN_GAP + runs.lane[index] * LANE


def place_boxes(nodes, gaps, shift):
    """{id: (x, y, width, height)} for every node and band title."""
    return {node_id: (gaps.left[node.first_column], node.y + shift, gaps.start[node.last_column] - gaps.left[node.first_column], node.height)
            for node_id, node in nodes.items()}


def end_ratios(geometry, index):
    """How far down its node each end of arrow index sits, 0 at the top and 1 at the bottom."""
    source, target, _ = geometry.wiring.arrows[index]
    return [(geometry.wiring.anchor_y[Slot(index, part)] - geometry.nodes[node_id].y) / geometry.nodes[node_id].height
            for part, node_id in ((SOURCE, source), (TARGET, target))]


def end_points(geometry, index, ratios):
    """The points where arrow index touches the border of its source and of its target."""
    source, target, _ = geometry.wiring.arrows[index]
    ends = geometry.wiring.ends[index]
    return [G.end_point(geometry.boxes[node_id], geometry.nodes[node_id].shape, side, ratio)
            for node_id, side, ratio in ((source, ends.source_side, ratios[0]), (target, ends.target_side, ratios[1]))]


def waypoints(geometry, index):
    """The corners of arrow index between its two ends. A short arrow bends once inside its gap. A long arrow leaves down
    or up a lane of the source gap, follows its run, and arrives along a lane of the target gap."""
    ends = geometry.wiring.ends[index]
    source_y = geometry.wiring.anchor_y[Slot(index, SOURCE)] + geometry.runs.shift
    target_y = geometry.wiring.anchor_y[Slot(index, TARGET)] + geometry.runs.shift
    if ends.source_gap == ends.target_gap:
        bend = lane_x(geometry.gaps, ends.source_gap, Slot(index, BEND))
        return [(bend, source_y), (bend, target_y)]
    leave = lane_x(geometry.gaps, ends.source_gap, Slot(index, SOURCE))
    arrive = lane_x(geometry.gaps, ends.target_gap, Slot(index, TARGET))
    height = run_y(geometry.runs, index)
    return [(leave, source_y), (leave, height), (arrive, height), (arrive, target_y)]


def build_route(geometry, index):
    """The route of arrow index: its sides, the path with both end points, and the ratio of each end."""
    ratios = end_ratios(geometry, index)
    start, stop = end_points(geometry, index, ratios)
    ends = geometry.wiring.ends[index]
    return {"sides": (ends.source_side, ends.target_side), "points": simplify([start] + waypoints(geometry, index) + [stop]), "ratios": ratios}


def finish_routes(routes, arrows):
    """Adds each label text and drops the two end points, which only place_labels needs: the path outside the nodes is what the scene keeps."""
    for route, (_, _, text) in zip(routes, arrows):
        route["text"] = text
        route["points"] = route["points"][1:-1]


def page_size(boxes, routes, runs):
    """(width, height) of the drawing, with PAGE_MARGIN beyond the last box, path or run."""
    right = max([x + width for x, _, width, _ in boxes.values()] + [x for route in routes for x, _ in route["points"]])
    return right + PAGE_MARGIN, runs.bottom + RUN_GAP + runs.count["bottom"] * LANE + PAGE_MARGIN


def plan(bands, labels, arrows):
    """bands is [(title, shape, [node id], nodes per column)], labels {node id: label}, arrows [(source id, target id, label text)].

    Returns {"boxes": {id: (x, y, w, h)}, "routes": [{"sides", "points", "ratio"}], "size": (width, height)}, routes in arrow order.
    """
    columns = layout_columns(bands, labels)
    wiring = wire_arrows(columns, arrows)
    gaps = space_gaps(columns, wiring, assign_gap_lanes(columns, wiring))
    runs = place_runs(columns, gaps, wiring)
    boxes = place_boxes(columns.nodes, gaps, runs.shift)
    geometry = Geometry(columns.nodes, boxes, wiring, gaps, runs)
    routes = [build_route(geometry, index) for index in range(len(arrows))]
    place_labels(routes, boxes, [text for _, _, text in arrows])
    finish_routes(routes, arrows)
    return {"boxes": boxes, "routes": routes, "size": page_size(boxes, routes, runs)}


def simplify(points):
    """The path without repeated points and without a point on a straight run."""
    path = []
    for point in points:
        if path and point == path[-1]:
            continue
        if len(path) > 1 and (path[-2][0] == path[-1][0] == point[0] or path[-2][1] == path[-1][1] == point[1]):
            path.pop()
        path.append(point)
    return path


LABEL_SIDES = (0, 1, -1, 2, -2, 3, -3)
LabelSearch = collections.namedtuple("LabelSearch", "path size obstacles segments")
Along = collections.namedtuple("Along", "ratio center horizontal")
Spot = collections.namedtuple("Spot", "overlaps crossings side_rank off_middle ratio offset box")


def near_a_bend(points, ratio):
    """1 when a label at ratio of the path sits within LABEL_BEND_PX of a corner, where the viewer rounds the path and moves the label."""
    lengths = [abs(end[0] - start[0]) + abs(end[1] - start[1]) for start, end in zip(points, points[1:])]
    position = ratio * sum(lengths)
    corners = [sum(lengths[:count]) for count in range(1, len(lengths))]
    return int(any(abs(position - corner) < G.LABEL_BEND_PX for corner in corners))


def crosses(box, start, stop):
    """True when the segment from start to stop, which is horizontal or vertical, passes through the box."""
    x, y, width, height = box
    return (min(start[0], stop[0]) < x + width and max(start[0], stop[0]) > x
            and min(start[1], stop[1]) < y + height and max(start[1], stop[1]) > y)


def segments_of(route):
    return list(zip(route["points"], route["points"][1:]))


def label_spot(search, along, side):
    """The Spot for a label centered on the path at along, shifted by side steps of one label height or width off the path."""
    width, height = search.size
    shift = side * ((height if along.horizontal else width) / 2 + G.LABEL_MARGIN_PX)
    offset = (0, shift) if along.horizontal else (shift, 0)
    box = (along.center[0] + offset[0] - width / 2, along.center[1] + offset[1] - height / 2, width, height)
    overlaps = sum(G.boxes_overlap(box, obstacle, G.LABEL_MARGIN_PX) for obstacle in search.obstacles) + near_a_bend(search.path, along.ratio)
    crossings = sum(crosses(box, start, stop) for start, stop in search.segments)
    return Spot(overlaps, crossings, abs(side), abs(along.ratio - 0.5), along.ratio, offset, box)


def best_spot(search):
    """The free Spot that other paths cross least, then the one on the path itself, then the one nearest the middle."""
    spots = []
    for ratio in RATIOS:
        along = Along(ratio, *G.point_along(search.path, ratio))
        spots += [label_spot(search, along, side) for side in LABEL_SIDES]
    return min(spots)


def longest_first(texts):
    """Indexes of texts, the one whose label takes most area first."""
    return sorted(range(len(texts)), key=lambda index: -math.prod(G.label_size(texts[index])))


def place_labels(routes, boxes, texts):
    """Sets route["ratio"] and route["offset"], the point of the path where the label sits and its shift beside the path.
    The longest labels go first. A spot is free when its box clears every node and every earlier label."""
    obstacles = list(boxes.values())
    for index in longest_first(texts):
        others = [segment for other, route in enumerate(routes) if other != index for segment in segments_of(route)]
        spot = best_spot(LabelSearch(routes[index]["points"], G.label_size(texts[index]), obstacles, others))
        routes[index].update(ratio=spot.ratio, offset=spot.offset)
        obstacles.append(spot.box)


def scene_offset(page, drawing):
    """(dx, dy) that moves the planned coordinates onto the scene, read off the first node that both of them hold."""
    spots = G.node_boxes(page)
    known = next(node_id for node_id in drawing["boxes"] if node_id in spots)
    return spots[known][0] - drawing["boxes"][known][0], spots[known][1] - drawing["boxes"][known][1]


def write_route(arrow, route, offset):
    """Writes the sides, the path and the label of one planned route into its connector."""
    for end, side, ratio in zip((arrow["source"], arrow["target"]), route["sides"], route["ratios"]):
        end.update(portId=None, anchor={"kind": "side", "side": side, "ratio": ratio})
    arrow["route"] = {"kind": "orthogonal", "ownership": "manual"}
    arrow["waypoints"] = [{"x": x + offset[0], "y": y + offset[1]} for x, y in route["points"]]
    if arrow["labels"]:
        arrow["labels"][0].update(text=route["text"], pathRatio=route["ratio"], offset=dict(zip("xy", route["offset"])))


def grow_frame(page, size):
    """Widens and heightens the page frame to the planned size, never smaller than it was."""
    frame = next(node for node in page["nodes"] if node["parentId"] is None and node["kind"] == "frame")
    frame["size"] = {"width": max(frame["size"]["width"], size[0]), "height": max(frame["size"]["height"], size[1])}


def route_scene(scene, drawing):
    """Writes the path, the side and place of each end, the label text and the label position of every planned arrow into the scene,
    and grows the page frame to hold the paths. Each route names its arrow in route["connector"]."""
    page = scene["pages"][0]
    offset = scene_offset(page, drawing)
    connectors = {connector["id"]: connector for connector in page["connectors"]}
    for route in drawing["routes"]:
        write_route(connectors[route["connector"]], route, offset)
    grow_frame(page, drawing["size"])
