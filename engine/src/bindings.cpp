// Python bindings: the gateway calls straight into the C++ engine.
#include "order_book.hpp"

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

namespace py = pybind11;
using namespace sentinel;

PYBIND11_MODULE(sentinel_engine, m) {
    m.doc() = "Sentinel C++ matching engine";

    py::enum_<Side>(m, "Side").value("Buy", Side::Buy).value("Sell", Side::Sell);
    py::enum_<OrderType>(m, "OrderType")
        .value("Limit", OrderType::Limit).value("Market", OrderType::Market);
    py::enum_<RejectReason>(m, "RejectReason")
        .value("None_", RejectReason::None).value("DuplicateId", RejectReason::DuplicateId)
        .value("BadQty", RejectReason::BadQty).value("BadPrice", RejectReason::BadPrice)
        .value("UnknownId", RejectReason::UnknownId);

    py::class_<Fill>(m, "Fill")
        .def_readonly("taker", &Fill::taker).def_readonly("maker", &Fill::maker)
        .def_readonly("taker_trader", &Fill::taker_trader)
        .def_readonly("maker_trader", &Fill::maker_trader)
        .def_readonly("taker_side", &Fill::taker_side)
        .def_readonly("price", &Fill::price).def_readonly("qty", &Fill::qty);

    py::class_<SubmitResult>(m, "SubmitResult")
        .def_readonly("reject", &SubmitResult::reject).def_readonly("fills", &SubmitResult::fills)
        .def_readonly("resting", &SubmitResult::resting)
        .def_readonly("cancelled", &SubmitResult::cancelled);

    py::class_<Level>(m, "Level")
        .def_readonly("price", &Level::price).def_readonly("qty", &Level::qty)
        .def_readonly("orders", &Level::orders);

    py::class_<OrderBook>(m, "OrderBook")
        .def(py::init<>())
        .def("submit", &OrderBook::submit, py::arg("type"), py::arg("side"), py::arg("id"),
             py::arg("price"), py::arg("qty"), py::arg("trader") = 0)
        .def("cancel", &OrderBook::cancel)
        .def("reduce", &OrderBook::reduce)
        .def("best_bid", &OrderBook::best_bid)
        .def("best_ask", &OrderBook::best_ask)
        .def("depth", &OrderBook::depth)
        .def("order_count", &OrderBook::order_count);
}
