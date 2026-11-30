// One JSON request on stdin: {"path": in.v, "output": out.v, "passes": [...]}.
// Applies the passes in order to the XAG, proves the result equivalent to the
// input with SAT, writes structural Verilog and reports the network after each
// pass on stdout. Diagnostics go to stderr.
#include <chrono>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

#include <lorina/verilog.hpp>
#include <nlohmann/json.hpp>

#include <mockturtle/algorithms/cleanup.hpp>
#include <mockturtle/algorithms/cut_rewriting.hpp>
#include <mockturtle/algorithms/equivalence_checking.hpp>
#include <mockturtle/algorithms/functional_reduction.hpp>
#include <mockturtle/algorithms/linear_resynthesis.hpp>
#include <mockturtle/algorithms/miter.hpp>
#include <mockturtle/algorithms/node_resynthesis/bidecomposition.hpp>
#include <mockturtle/algorithms/node_resynthesis/xag_npn.hpp>
#include <mockturtle/algorithms/refactoring.hpp>
#include <mockturtle/algorithms/window_rewriting.hpp>
#include <mockturtle/algorithms/xag_algebraic_rewriting.hpp>
#include <mockturtle/algorithms/xag_balancing.hpp>
#include <mockturtle/algorithms/xag_optimization.hpp>
#include <mockturtle/algorithms/xag_resub_withDC.hpp>
#include <mockturtle/io/verilog_reader.hpp>
#include <mockturtle/io/write_verilog.hpp>
#include <mockturtle/networks/xag.hpp>
#include <mockturtle/utils/cost_functions.hpp>
#include <mockturtle/views/depth_view.hpp>
#include <mockturtle/views/fanout_view.hpp>
#include <mockturtle/views/topo_view.hpp>

using json = nlohmann::json;
namespace mt = mockturtle;
using xag_t = mt::xag_network;

// AND and XOR counts, logic depth and multiplicative depth (AND levels).
json describe(xag_t const& xag) {
    uint32_t ands = 0, xors = 0;
    mt::node_map<uint32_t, xag_t> level(xag, 0), and_level(xag, 0);
    mt::topo_view topo{xag};
    topo.foreach_gate([&](auto n) {
        uint32_t l = 0, m = 0;
        xag.foreach_fanin(n, [&](auto f) {
            l = std::max(l, level[xag.get_node(f)]);
            m = std::max(m, and_level[xag.get_node(f)]);
        });
        const bool is_and = xag.is_and(n);
        (is_and ? ands : xors)++;
        level[n] = l + 1;
        and_level[n] = m + (is_and ? 1 : 0);
    });
    uint32_t depth = 0, mult_depth = 0;
    xag.foreach_po([&](auto f) {
        depth = std::max(depth, level[xag.get_node(f)]);
        mult_depth = std::max(mult_depth, and_level[xag.get_node(f)]);
    });
    return {{"and", ands}, {"xor", xors}, {"depth", depth}, {"mult_depth", mult_depth}};
}

xag_t refactor(xag_t xag) {
    mt::bidecomposition_resynthesis<xag_t> resyn;
    mt::refactoring(xag, resyn);
    return mt::cleanup_dangling(xag);
}

// 4-input cut rewriting from the complete XAG database; a replacement is kept
// only when it lowers the AND count (XOR gates cost nothing).
xag_t rewrite(xag_t const& xag) {
    static const mt::xag_npn_resynthesis<xag_t, xag_t, mt::xag_npn_db_kind::xag_complete> resyn;
    mt::cut_rewriting_params ps;
    ps.cut_enumeration_ps.cut_size = 4;
    auto result = mt::cut_rewriting<xag_t, decltype(resyn), mt::mc_cost<xag_t>>(xag, resyn, ps);
    return mt::cleanup_dangling(result);
}

// Resubstitution that minimizes the AND count, using don't cares in windows.
xag_t resub(xag_t xag) {
    mt::resubstitution_params ps;
    ps.max_pis = 8;
    ps.max_inserts = 1;
    // The pinned entry point instantiates its divisor collector on the bare
    // network type, which then lacks levels and fanouts; pass the views in.
    mt::depth_view dxag{xag};
    mt::fanout_view fxag{dxag};
    mt::resubstitution_minmc_withDC(fxag, ps);
    return mt::cleanup_dangling(xag);
}

// Satisfiability don't cares turn some AND gates into XNOR gates; AND gates
// with a constant or repeated fanin are removed.
xag_t dont_cares(xag_t const& xag) {
    auto result = mt::xag_dont_cares_optimization(xag);
    result = mt::xag_constant_fanin_optimization(result);
    return mt::cleanup_dangling(result);
}

// SAT sweeping: merge nodes that simulation suggests and SAT proves equivalent.
xag_t fraig(xag_t xag) {
    mt::functional_reduction(xag);
    return mt::cleanup_dangling(xag);
}

// Rebalance associative AND and XOR chains to minimize logic levels.
xag_t balance(xag_t xag) {
    mt::xag_balance(xag);
    return mt::cleanup_dangling(xag);
}

// Algebraic depth rewriting where only AND gates count as a level, so it
// targets the multiplicative depth.
xag_t depth(xag_t xag) {
    mt::depth_view<xag_t, mt::mc_cost<xag_t>> dxag{xag};
    mt::xag_algebraic_depth_rewriting_params ps;
    ps.strategy = mt::xag_algebraic_depth_rewriting_params::dfs;
    mt::xag_algebraic_depth_rewriting(dxag, ps);
    return mt::cleanup_dangling(xag);
}

// Paar's heuristic on the linear (XOR-only) layers between the AND gates. The
// pinned Paar implementation rejects complemented edges, so each output of the
// linear layer is split into its set of inputs and a constant: Paar shares
// XOR gates between the sets, and the constants become output complements.
xag_t linear(xag_t const& xag) {
    uint32_t num_ands = 0;
    xag.foreach_gate([&](auto n) { num_ands += xag.is_and(n) ? 1 : 0; });
    const auto layer = mt::extract_linear_circuit(xag).first;

    using form = std::pair<std::vector<bool>, bool>;  // input set, constant
    const auto width = layer.num_pis();
    mt::node_map<form, xag_t> forms(layer, form{std::vector<bool>(width, false), false});
    layer.foreach_pi([&](auto n, auto i) { forms[n].first[i] = true; });
    mt::topo_view topo{layer};
    topo.foreach_gate([&](auto n) {
        form f{std::vector<bool>(width, false), false};
        layer.foreach_fanin(n, [&](auto s) {
            auto const& g = forms[layer.get_node(s)];
            for (uint32_t i = 0; i < width; ++i) f.first[i] = f.first[i] != g.first[i];
            f.second = f.second != (g.second != layer.is_complemented(s));
        });
        forms[n] = f;
    });

    xag_t plain;
    std::vector<xag_t::signal> pis;
    for (uint32_t i = 0; i < width; ++i) pis.push_back(plain.create_pi());
    // Outputs without inputs are constants; Paar only sees the others.
    std::vector<bool> constants, empty;
    layer.foreach_po([&](auto s) {
        auto const& f = forms[layer.get_node(s)];
        auto out = plain.get_constant(false);
        bool first = true;
        for (uint32_t i = 0; i < width; ++i)
            if (f.first[i]) { out = first ? pis[i] : plain.create_xor(out, pis[i]); first = false; }
        if (!first) plain.create_po(out);
        empty.push_back(first);
        constants.push_back(f.second != layer.is_complemented(s));
    });
    const auto shared = plain.num_pos() ? mt::linear_resynthesis_paar(plain) : plain;

    // Copy the shared layer and complement the outputs that carry a constant.
    xag_t fixed;
    mt::node_map<xag_t::signal, xag_t> map(shared);
    map[shared.get_constant(false)] = fixed.get_constant(false);
    shared.foreach_pi([&](auto n) { map[n] = fixed.create_pi(); });
    mt::topo_view stopo{shared};
    stopo.foreach_gate([&](auto n) {
        std::vector<xag_t::signal> fs;
        shared.foreach_fanin(n, [&](auto s) { fs.push_back(map[shared.get_node(s)] ^ shared.is_complemented(s)); });
        map[n] = shared.is_xor(n) ? fixed.create_xor(fs[0], fs[1]) : fixed.create_and(fs[0], fs[1]);
    });
    std::vector<xag_t::signal> outs;
    shared.foreach_po([&](auto s) { outs.push_back(map[shared.get_node(s)] ^ shared.is_complemented(s)); });
    for (uint32_t i = 0, j = 0; i < empty.size(); ++i)
        fixed.create_po((empty[i] ? fixed.get_constant(false) : outs[j++]) ^ constants[i]);
    return mt::cleanup_dangling(mt::merge_linear_circuit(fixed, num_ands));
}

// Window rewriting with multi-output windows until the size stops improving.
xag_t window(xag_t xag) {
    mt::window_rewriting_params ps;
    ps.cut_size = 6;
    ps.num_levels = 5;
    uint32_t before;
    do {
        before = xag.num_gates();
        mt::window_rewriting(xag, ps);
        xag = mt::cleanup_dangling(xag);
    } while (xag.num_gates() < before);
    return xag;
}

const std::map<std::string, std::function<xag_t(xag_t const&)>>& passes() {
    static const std::map<std::string, std::function<xag_t(xag_t const&)>> table = {
        {"refactor", refactor}, {"rewrite", rewrite}, {"resub", resub},
        {"dc", dont_cares},     {"fraig", fraig},     {"balance", balance},
        {"depth", depth},       {"linear", linear},   {"window", window},
    };
    return table;
}

int main() {
    try {
        json request;
        std::cin >> request;
        const auto path = request.at("path").get<std::string>();
        const auto output = request.at("output").get<std::string>();
        const auto names = request.at("passes").get<std::vector<std::string>>();
        for (auto const& name : names)
            if (!passes().count(name)) throw std::runtime_error("Unknown pass: " + name);

        xag_t source;
        if (lorina::read_verilog(path, mt::verilog_reader(source)) != lorina::return_code::success ||
            source.num_pos() == 0)
            throw std::runtime_error("Verilog parse failed or has no outputs: " + path);
        source = mt::cleanup_dangling(source);

        json steps = json::array();
        json row = describe(source);
        row["pass"] = "input";
        row["seconds"] = 0.0;
        steps.push_back(row);
        xag_t xag = source;
        for (auto const& name : names) {
            const auto start = std::chrono::steady_clock::now();
            xag = passes().at(name)(xag);
            row = describe(xag);
            row["pass"] = name;
            row["seconds"] = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
            steps.push_back(row);
        }
        if (xag.num_pis() != source.num_pis() || xag.num_pos() != source.num_pos())
            throw std::runtime_error("A pass changed the interface");

        const auto start = std::chrono::steady_clock::now();
        const auto m = mt::miter<xag_t>(source, xag);
        if (!m) throw std::runtime_error("Cannot build the miter");
        const auto equivalent = mt::equivalence_checking(*m);
        if (equivalent && !*equivalent) throw std::runtime_error("Optimized network is not equivalent");
        const double check_seconds =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();

        // Optionally, prove the result equivalent to a second network with the
        // same interface (for example, a rewritten predicate against the
        // library's). Unlike the check above, a difference is reported, not raised.
        json reference_equivalent = nullptr;
        double reference_seconds = 0.0;
        if (request.contains("reference")) {
            const auto reference_path = request.at("reference").get<std::string>();
            xag_t reference;
            if (lorina::read_verilog(reference_path, mt::verilog_reader(reference)) !=
                lorina::return_code::success)
                throw std::runtime_error("Verilog parse failed: " + reference_path);
            if (reference.num_pis() != xag.num_pis() || reference.num_pos() != xag.num_pos())
                throw std::runtime_error("The reference has a different interface");
            const auto reference_start = std::chrono::steady_clock::now();
            const auto r = mt::miter<xag_t>(reference, xag);
            if (!r) throw std::runtime_error("Cannot build the reference miter");
            const auto same = mt::equivalence_checking(*r);
            if (same) reference_equivalent = *same;
            reference_seconds =
                std::chrono::duration<double>(std::chrono::steady_clock::now() - reference_start).count();
        }

        std::ofstream os(output);
        if (!os) throw std::runtime_error("Cannot write " + output);
        if (source.num_pis() == 0) {
            // A module without inputs is copied, as the bridge's reader rejects
            // the empty port list that write_verilog would declare.
            std::ifstream in(path);
            os << in.rdbuf();
        } else {
            mt::write_verilog(xag, os);
        }
        os.close();

        json result = {{"steps", steps},
                       {"equivalent", equivalent ? json(*equivalent) : json(nullptr)},
                       {"check_seconds", check_seconds}};
        if (request.contains("reference")) {
            result["reference_equivalent"] = reference_equivalent;
            result["reference_seconds"] = reference_seconds;
        }
        std::cout << result.dump() << '\n';
    } catch (std::exception const& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
