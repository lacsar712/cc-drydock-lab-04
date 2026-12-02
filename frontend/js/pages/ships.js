(function () {
  "use strict";
  var PAGE = "ships.js";
  var UI = window.DrydockUI;
  function loadRows() {
    return UI.apiGet("/api/ships").then(function (payload) {
      var items = payload.items || [];
      if (payload.alerts && payload.alerts.length) {
        console.info(PAGE, "alerts", payload.alerts.length);
      }
      return items;
    });
  }
  function render() {
    loadRows().then(function (items) {
      UI.renderTable("data-table", [
        { key: 'ship_name', label: '船名' },
        { key: 'imo_code', label: 'IMO' },
        { key: 'ship_type', label: '类型' },
        { key: 'dock_status', label: '坞修状态' },
        {
          key: 'formal_cert_no', label: '独占正式适航证（04 闸）',
          render: function (val, row) {
            if (!val) {
              var none = document.createElement('span');
              none.className = 'muted-cell';
              none.textContent = '无正式证（草案影不计齐套）';
              return none;
            }
            var wrap = document.createElement('span');
            wrap.className = 'cert-gate-cell';
            var no = document.createElement('span');
            no.className = 'mono-cell';
            no.textContent = val;
            no.title = row.cert_gate_key || '';
            var gate = document.createElement('span');
            gate.className = 'gate-sub';
            gate.textContent = row.cert_gate_key || '闸键待回填';
            wrap.appendChild(no);
            wrap.appendChild(gate);
            return wrap;
          },
        },
        { key: 'gross_tonnage', label: '总吨' },
      ], items);
    }).catch(function (err) {
      UI.flash(err.message || "加载失败", true);
    });
  }
  function buildForm() {
    var host = document.getElementById("form-fields");
    if (!host) { return; }
    host.innerHTML = "";
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "IMO编号 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "imo_code";
      input.dataset.key = "imo_code";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "船名 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "ship_name";
      input.dataset.key = "ship_name";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "船型 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "ship_type";
      input.dataset.key = "ship_type";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "总吨 ";
      var input = document.createElement("input");
      input.type = "number";
      input.name = "gross_tonnage";
      input.dataset.key = "gross_tonnage";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "船旗 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "flag_state";
      input.dataset.key = "flag_state";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
  }
  function readForm() {
    var data = {};
    document.querySelectorAll("[data-key]").forEach(function (node) {
      var key = node.dataset.key;
      if (node.type === "number") {
        data[key] = Number(node.value);
      } else {
        data[key] = node.value;
      }
    });
    return data;
  }
  document.getElementById("action-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var body = readForm();
    UI.apiPost("/api/ships", body).then(function () {
      UI.flash("已写入坞检库", false);
      render();
    }).catch(function (err) {
      UI.flash(err.message, true);
    });
  });
  document.addEventListener('DOMContentLoaded', function () {
    buildForm();
    render();
  });
})();
