"""源码「接口 -> 表」映射测试。"""

from __future__ import annotations

from pathlib import Path

from app.services.source_table_map import (
    build_endpoint_table_map,
    extract_sql_tables,
    match_endpoint_tables,
    scan_java_sources,
)

CONTROLLER = """
package demo.order;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/v1/orders")
public class OrderController {

    @Autowired
    OrderService orderService;

    @PostMapping("page")
    public Object page() { return orderService.page(null); }

    @GetMapping("/{id}")
    public Object detail(String id) { return orderService.detail(id); }
}
"""

SERVICE = """
package demo.order;

import org.springframework.beans.factory.annotation.Autowired;

public class OrderServiceImpl implements OrderService {

    @Autowired
    private NptsOrderDao nptsOrderDao;

    @Autowired
    private NptsOrderItemDao nptsOrderItemDao;

    public Object page(Object req) {
        return nptsOrderDao.query();
    }

    public Object detail(String id) {
        Object head = nptsOrderDao.findById(id);
        Object items = nptsOrderItemDao.query();
        return head;
    }
}
"""

DAO_HEAD = """
package demo.order;

public class NptsOrderDao extends EpHibernateBaseRepository<NptsOrder, Long> {
}
"""

DAO_ITEM = """
package demo.order;

public class NptsOrderItemDao extends EpHibernateBaseRepository<NptsOrderItem, Long> {
}
"""

ENTITY_HEAD = """
package demo.po;

import javax.persistence.*;

@Entity
@Table(name = "NPTS_ORDER")
public class NptsOrder {
}
"""

ENTITY_ITEM = """
package demo.po;

import javax.persistence.*;

@Entity
@Table(name = "NPTS_ORDER_ITEM")
public class NptsOrderItem {
}
"""


def _write(tmp_path: Path, relative: str, content: str) -> None:
    target = tmp_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _build_module(tmp_path: Path) -> Path:
    root = tmp_path / "module"
    _write(root, "java/demo/order/OrderController.java", CONTROLLER)
    _write(root, "java/demo/order/OrderServiceImpl.java", SERVICE)
    _write(root, "java/demo/order/NptsOrderDao.java", DAO_HEAD)
    _write(root, "java/demo/order/NptsOrderItemDao.java", DAO_ITEM)
    _write(root, "java/demo/po/NptsOrder.java", ENTITY_HEAD)
    _write(root, "java/demo/po/NptsOrderItem.java", ENTITY_ITEM)
    return root


def test_build_endpoint_table_map_follows_call_chain(tmp_path):
    root = _build_module(tmp_path)
    mappings = build_endpoint_table_map(str(root))
    by_path = {(m.http_method, m.path): m.tables for m in mappings}

    assert ("POST", "/v1/orders/page") in by_path
    assert by_path[("POST", "/v1/orders/page")] == ["NPTS_ORDER"]
    # 子资源接口应该同时带出主表和子表
    assert by_path[("GET", "/v1/orders/{id}")] == [
        "NPTS_ORDER",
        "NPTS_ORDER_ITEM",
    ]


def test_scan_java_sources_parses_controller_and_entity(tmp_path):
    root = _build_module(tmp_path)
    types = scan_java_sources(str(root))
    assert types["OrderController"].is_controller is True
    assert types["OrderController"].base_path == "/v1/orders"
    assert types["OrderController"].injections["orderService"] == "OrderService"
    assert types["NptsOrder"].table_name == "NPTS_ORDER"
    assert types["NptsOrderDao"].entity_type == "NptsOrder"


def test_match_endpoint_tables_handles_path_parameters(tmp_path):
    root = _build_module(tmp_path)
    mappings = build_endpoint_table_map(str(root))
    tables = match_endpoint_tables(
        "{{baseUrl}}/v1/orders/12345", "GET", mappings
    )
    assert "NPTS_ORDER" in tables


def test_match_endpoint_tables_returns_empty_for_unknown_path(tmp_path):
    root = _build_module(tmp_path)
    mappings = build_endpoint_table_map(str(root))
    assert match_endpoint_tables("/v1/unknown/thing", "GET", mappings) == []


def test_extract_sql_tables_from_native_sql():
    body = """
    String sql = "select * from NPTS_EML_HEAD where id = ?";
    String sql2 = "update NPTS_EML_EXG set a = 1";
    """
    tables = extract_sql_tables(body)
    assert "NPTS_EML_HEAD" in tables
    assert "NPTS_EML_EXG" in tables


def test_missing_source_directory_returns_empty(tmp_path):
    assert build_endpoint_table_map(str(tmp_path / "not-exist")) == []
