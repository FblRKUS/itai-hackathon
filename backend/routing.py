"""Directed road routing with observable closures and time-dependent edge costs."""

from collections import OrderedDict
import networkx as nx


def traffic_level(minute):
    hour = (7 + minute / 60) % 24
    if 7 <= hour < 10:
        return 1.7
    if 17 <= hour < 20:
        return 1.9
    return 1.0


class RoadNetwork:
    def __init__(self, data):
        self.nodes = data['nodes']
        self.graph = nx.DiGraph()
        self.graph.add_nodes_from(range(len(self.nodes)))
        self.edges = {}
        for i, (a, b, km, coords, road_id, sensitivity) in enumerate(data['edges']):
            self.graph.add_edge(a, b, km=km, coordinates=coords, road_id=road_id,
                                sensitivity=sensitivity, edge_id=i)
            self.edges[i] = (a, b)
        self.closed = frozenset()
        self.trees = OrderedDict()

    def close(self, road_ids):
        value = frozenset(road_ids)
        if value != self.closed:
            self.closed = value
            self.trees.clear()

    def edge_minutes(self, edge_id, minute, speed):
        a, b = self.edges[edge_id]
        data = self.graph[a][b]
        return data['km'] / speed * 60 * (1 + data['sensitivity'] * (traffic_level(minute) - 1))

    def route(self, origin, destination, minute, speed):
        level = traffic_level(minute)
        cache_key = (origin, level, speed)
        if cache_key not in self.trees:
            def weight(a, b, data):
                if data['road_id'] in self.closed:
                    return None
                return data['km'] / speed * 60 * (1 + data['sensitivity'] * (level - 1))
            self.trees[cache_key] = nx.dijkstra_predecessor_and_distance(self.graph, origin, weight=weight)
            if len(self.trees) > 64:
                self.trees.popitem(last=False)
        self.trees.move_to_end(cache_key)
        predecessors, lengths = self.trees[cache_key]
        if destination not in lengths:
            return None
        route = [destination]
        while route[-1] != origin:
            route.append(predecessors[route[-1]][0])
        route.reverse()
        edges = [self.graph[a][b] for a, b in zip(route, route[1:])]
        points = []
        for edge in edges:
            points.extend(edge['coordinates'] if not points else edge['coordinates'][1:])
        return dict(nodes=route, edge_ids=[e['edge_id'] for e in edges],
                    roads=[e['road_id'] for e in edges], distance_km=sum(e['km'] for e in edges),
                    minutes=lengths[destination], path=points or [self.nodes[origin]])
