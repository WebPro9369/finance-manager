import pytest

import network


def test_parse_addresses_and_ranges():
    assert network.parse("192.168.1.20, 192.168.1.20\n10.0.0.5/24  ") == [
        "192.168.1.20/32",
        "10.0.0.0/24",
    ]
    assert network.parse("") == []
    assert [network.show(r) for r in network.parse("192.168.1.20 10.0.0.0/24")] == [
        "192.168.1.20",
        "10.0.0.0/24",
    ]
    with pytest.raises(ValueError, match="192.168.1.300"):
        network.parse("192.168.1.20\n192.168.1.300")


def test_only_listed_computers_get_in():
    rules = network.parse("192.168.1.20 10.0.0.0/24")
    assert network.is_allowed("192.168.1.20", rules)
    assert network.is_allowed("10.0.0.77", rules)
    assert network.is_allowed("::ffff:10.0.0.77", rules)
    assert not network.is_allowed("192.168.1.21", rules)
    assert not network.is_allowed("fe80::1", rules)
    assert not network.is_allowed("not an address", rules)
    assert network.tidy("::ffff:10.0.0.77") == "10.0.0.77" and network.tidy(None) is None


def test_empty_list_and_the_server_computer_are_always_let_in():
    assert network.is_allowed("203.0.113.9", [])
    rules = network.parse("192.168.1.20")
    assert network.is_allowed(None, rules)
    assert network.is_allowed("127.0.0.1", rules)
    assert network.is_allowed("::1", rules)


def test_saving_the_list(tmp_path):
    path = tmp_path / "finance.db"
    assert network.get_allowed(path) == []
    network.set_allowed("192.168.1.20\n192.168.1.0/28", path, own_ip="192.168.1.20")
    assert network.get_allowed(path) == ["192.168.1.20/32", "192.168.1.0/28"]

    with pytest.raises(ValueError, match="shut out"):
        network.set_allowed("192.168.1.99", path, own_ip="192.168.1.20")
    with pytest.raises(ValueError, match="not an address"):
        network.set_allowed("office", path)
    assert network.get_allowed(path) == ["192.168.1.20/32", "192.168.1.0/28"]

    network.set_allowed("", path, own_ip="192.168.1.20")  # empty again: everyone
    assert network.get_allowed(path) == []
