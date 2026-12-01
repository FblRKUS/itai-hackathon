import pytest

from backend.routing import RoadNetwork


def network():
    return RoadNetwork({
        'nodes': [[-93, 45], [-92.999, 45], [-92.998, 45], [-92.999, 45.001]],
        'edges': [
            [0, 1, 1, [[-93, 45], [-92.999, 45]], 'a', 1],
            [1, 2, 1, [[-92.999, 45], [-92.998, 45]], 'b', 1],
            [0, 3, 2, [[-93, 45], [-92.999, 45.001]], 'c', 0],
            [3, 2, 2, [[-92.999, 45.001], [-92.998, 45]], 'd', 0],
        ],
    })


def test_paths_obey_direction_and_closures():
    road = network()
    assert road.route(0, 2, 300, 30)['roads'] == ['a', 'b']
    road.close({'b'})
    assert road.route(0, 2, 300, 30)['roads'] == ['c', 'd']
    assert road.route(2, 0, 300, 30) is None
    road.close({'b', 'd'})
    assert road.route(0, 2, 300, 30) is None
    road.close(set())
    assert road.route(0, 0, 0, 30)['distance_km'] == 0


def test_rush_hour_changes_time_and_can_change_path():
    road = network()
    offpeak = road.route(0, 2, 300, 30)
    rush = road.route(0, 2, 0, 30)
    assert rush['minutes'] > offpeak['minutes']
    assert road.route(0, 2, 1440, 30) == rush


def test_route_reports_actual_geometry_and_edge_lengths():
    road = network()
    route = road.route(0, 2, 300, 30)
    assert route['path'][0] == [-93, 45]
    assert route['path'][-1] == [-92.998, 45]
    assert route['distance_km'] == 2
    assert route['minutes'] == pytest.approx(4)
    assert route['nodes'] == [0, 1, 2]
