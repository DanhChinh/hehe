// ==========================================
// 1. BIẾN TOÀN CỤC & HÀM HỖ TRỢ GIAO DIỆN
// ==========================================
let chartInstances = []; // Lưu danh sách các cặp biểu đồ đã tạo
let overallMoneyChartInstance = null;

// Màu tên model được xác định theo thứ tự, dùng chung giữa bảng và biểu đồ.
const MODEL_COLORS = [
    '#38bdf8', '#fb7185', '#34d399', '#fbbf24', '#a78bfa',
    '#f97316', '#22d3ee', '#e879f9', '#a3e635', '#60a5fa'
];

function getModelColor(index) {
    return MODEL_COLORS[index % MODEL_COLORS.length];
}

if (window.Chart) {
    Chart.defaults.color = '#94a3b8';
    Chart.defaults.borderColor = 'rgba(148, 163, 184, 0.12)';
    Chart.defaults.font.family = "'Inter', -apple-system, BlinkMacSystemFont, sans-serif";
}

function darkChartOptions(showLegend = true) {
    return {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: {
                display: showLegend,
                labels: { color: '#94a3b8', boxWidth: 10, font: { size: 10 } }
            }
        },
        scales: {
            x: {
                ticks: { color: '#64748b', maxTicksLimit: 6, font: { size: 10 } },
                grid: { color: 'rgba(148, 163, 184, 0.08)' }
            },
            y: {
                ticks: { color: '#94a3b8', font: { size: 10 } },
                grid: { color: 'rgba(148, 163, 184, 0.08)' }
            }
        }
    };
}

/**
 * Hàm cập nhật màu viền Card khi trạng thái isPlay thay đổi
 */
function updateCardPlayStyle(index, isPlay) {
    const cardElement = document.getElementById(`cardMain_${index}`);
    if (cardElement) {
        if (isPlay) {
            cardElement.classList.add('card-active-play');
        } else {
            cardElement.classList.remove('card-active-play');
        }
    }
}

/**
 * Hàm tạo cấu trúc HTML cho danh sách các phần tử
 * @param {number} count - Số lượng phần tử cần hiển thị
 */
function ensureChartContainers(count) {
    const wrapper = document.querySelector('.charts-wrapper');
    if (!wrapper) return;

    const currentCards = wrapper.querySelectorAll('.chart-pair-group');
    
    if (currentCards.length < count) {
        for (let i = currentCards.length; i < count; i++) {
            const groupDiv = document.createElement('div');
            groupDiv.className = 'chart-pair-group col-12 mb-3';
            groupDiv.innerHTML = `
                <div class="d-flex align-items-center justify-content-between mb-2">
                    <h3 class="mb-0 fs-6 fw-bold mono"><span id="chartModelName_${i}">Model ${String(i + 1).padStart(2, '0')}</span> <span id="chartModelMeta_${i}" class="model-meta-pill"></span></h3>
                </div>

                <section class="model-chart-section" aria-label="Biểu đồ model ${i + 1}">
                    <div id="chartsWrapper_${i}" class="row g-2 align-items-stretch">
                        <div class="col-12" id="block1_${i}">
                            <div id="cardMain_${i}" class="card h-100 p-2">
                                <h2 class="chart-title mb-1">Cumulative Line Chart</h2>
                                <div class="chart-container position-relative">
                                    <canvas id="gameChart_${i}"></canvas>
                                </div>
                            </div>
                        </div>
                        <div class="col-12" id="block2and3_${i}">
                            <div class="card h-100 p-2">
                                <h2 class="chart-title mb-1">Equity Curve (Gold)</h2>
                                <div class="chart-container position-relative">
                                    <canvas id="rawScoreChart_${i}"></canvas>
                                </div>
                            </div>
                        </div>
                    </div>
                </section>
            `;
            wrapper.appendChild(groupDiv);
        }
    }
}

// ==========================================
// 2. HÀM KHỞI TẠO HOẶC CẬP NHẬT THEO MẢNG DỮ LIỆU
// ==========================================
function renderMultipleCharts(dataArray) {
    if (!Array.isArray(dataArray) || dataArray.length === 0) return;

    renderOverallTradingSummary(dataArray);

    // Đảm bảo giao diện HTML có đủ số lượng canvas và form tương ứng với kích thước mảng
    ensureChartContainers(dataArray.length);
    renderModelManagementTable(dataArray);

    // Duyệt qua từng phần tử trong mảng dữ liệu trả về từ server
    dataArray.forEach((item, index) => {
        const historyTm = item.history_tm || [];
        const chartName = document.getElementById(`chartModelName_${index}`);
        const chartMeta = document.getElementById(`chartModelMeta_${index}`);
        if (chartName) chartName.textContent = item.name || `Model ${String(index + 1).padStart(2, '0')}`;
        if (chartName) chartName.style.color = getModelColor(index);
        if (chartMeta) chartMeta.textContent = `${item.horizon || ''}${item.valAccuracy !== undefined ? ` · ${(Number(item.valAccuracy) * 100).toFixed(1)}%` : ''}`;
        const historyMm = item.history_mm || [];
        
        const labels = historyTm.map((_, i) => i + 1);
        
        // Tính toán 2-sigma cho biểu đồ cumulative (history_tm)
        let upper2Sigma = [];
        let lower2Sigma = [];
        historyTm.forEach((_, i) => {
            let n = i + 1;
            let sigma = Math.sqrt(n);
            upper2Sigma.push(+(2 * sigma).toFixed(2));
            lower2Sigma.push(-(2 * sigma).toFixed(2));
        });

        // --- ĐỔ DỮ LIỆU VÀO CÁC FORM CONTROLS BẰNG ID ĐỂ TRÁNH NHẦM LẪN ---
        // Tô màu viền Card dựa theo giá trị isPlay từ Server đổ xuống
        updateCardPlayStyle(index, !!item.isPlay);

        // Kiểm tra xem cặp biểu đồ thứ `index` đã được khởi tạo instance chưa
        if (!chartInstances[index]) {
            // --- KHỞI TẠO MỚI CHO CẶP THỨ INDEX ---
            const ctx1 = document.getElementById(`gameChart_${index}`).getContext('2d');
            const ctx2 = document.getElementById(`rawScoreChart_${index}`).getContext('2d');

            const tmChart = new Chart(ctx1, {
                type: 'line',
                data: {
                    labels: labels,
                    datasets: [
                        { label: 'Cumsum', data: historyTm, borderColor: '#38bdf8', borderWidth: 2, pointRadius: 0, fill: true, backgroundColor: 'rgba(56, 189, 248, 0.12)', tension: 0.3 },
                        { label: '+2σ', data: upper2Sigma, borderColor: 'rgba(16, 185, 129, 0.75)', borderWidth: 1.2, borderDash: [4, 4], pointRadius: 0, fill: false },
                        { label: '-2σ', data: lower2Sigma, borderColor: 'rgba(244, 63, 94, 0.75)', borderWidth: 1.2, borderDash: [4, 4], pointRadius: 0, fill: false }
                    ]
                },
                options: darkChartOptions(true)
            });

            const mmChart = new Chart(ctx2, {
                type: 'line',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'Gold',
                        data: historyMm,
                        borderColor: '#a78bfa',
                        borderWidth: 2,
                        pointRadius: 0,
                        fill: true,
                        backgroundColor: 'rgba(167, 139, 250, 0.14)',
                        tension: 0.3
                    }]
                },
                options: darkChartOptions(false)
            });

            // Lưu instance lại để lần sau chỉ update thay vì tạo mới
            chartInstances[index] = { tmChart, mmChart };

        } else {
            // --- CẬP NHẬT DỮ LIỆU CHO CẶP ĐÃ TỒN TẠI ---
            const { tmChart, mmChart } = chartInstances[index];

            // Cập nhật Biểu đồ TM
            tmChart.data.labels = labels;
            tmChart.data.datasets[0].data = historyTm;
            tmChart.data.datasets[1].data = upper2Sigma;
            tmChart.data.datasets[2].data = lower2Sigma;
            tmChart.update();

            // Cập nhật Biểu đồ MM
            mmChart.data.labels = labels;
            mmChart.data.datasets[0].data = historyMm;
            mmChart.update();
        }
    });
}

function renderModelManagementTable(data) {
    const tbody = document.getElementById('modelManagementBody');
    if (!tbody) return;
    const active = document.activeElement;
    const focusKey = active?.dataset?.focusKey;
    const focusStart = active?.selectionStart;
    tbody.innerHTML = data.map((item, i) => `
        <tr>
            <td class="mono">${i + 1}</td><td><strong id="modelName_${i}" style="color: ${getModelColor(i)}">${item.name || `Model ${i + 1}`}</strong><small class="d-block model-meta-pill" id="modelMeta_${i}"></small></td>
            <td><input type="number" data-focus-key="tp-${i}" value="${item.tp ?? 50}" onchange="set_property(${i}, 'tp', +this.value)"></td>
            <td><input type="number" data-focus-key="sl-${i}" value="${item.sl ?? -50}" onchange="set_property(${i}, 'sl', +this.value)"></td>
            <td><input type="number" data-focus-key="volume-${i}" value="${item.volume ?? 1000}" onchange="set_property(${i}, 'volume', +this.value)"></td>
            <td class="mono">${item.invest ?? 0}</td>
            <td><select onchange="set_property(${i}, 'moneyManagementMethod', this.value)">
            <option value="fixed_fraction" ${item.moneyManagementMethod === 'fixed_fraction' ? 'selected' : ''}>2%</option>
                <option value="fractional_kelly" ${item.moneyManagementMethod === 'fractional_kelly' ? 'selected' : ''}>Kelly</option>
                <option value="mean_reversion_50" ${item.moneyManagementMethod === 'mean_reversion_50' ? 'selected' : ''}>Theo độ lệch 50%</option>
                <option value="contrarian_50" ${item.moneyManagementMethod === 'contrarian_50' ? 'selected' : ''}>Contrarian</option>
                <option value="fixed_amount" ${item.moneyManagementMethod === 'fixed_amount' ? 'selected' : ''}>1 gold</option>
            </select></td>
            <td><input type="checkbox" ${item.isPlay ? 'checked' : ''} onchange="set_property(${i}, 'isPlay', this.checked)"></td>
            <td><input type="checkbox" ${item.autoPlay ? 'checked' : ''} onchange="set_property(${i}, 'autoPlay', this.checked)"></td>
            <td><input type="checkbox" ${item.isReverse ? 'checked' : ''} onchange="set_property(${i}, 'isReverse', this.checked)"></td>
            <td class="mono model-performance">${((item.fullAccuracy ?? 0.5) * 100).toFixed(1)}% <small>30: ${((item.recentAccuracy ?? 0.5) * 100).toFixed(1)}%</small></td>
        </tr>`).join('');
    if (focusKey) {
        const next = tbody.querySelector(`[data-focus-key="${focusKey}"]`);
        if (next) { next.focus(); if (focusStart !== null) next.setSelectionRange?.(focusStart, focusStart); }
    }
}

// ==========================================
// 3. GỬI SỰ KIỆN LÊN SERVER QUA SOCKET.IO
// ==========================================
function set_property(idx, prop, val) {
    console.log(idx, prop, val);

    // Cập nhật ngay giao diện tô màu viền nếu thao tác thuộc tính 'isPlay' trên UI
    if (prop === 'isPlay') {
        updateCardPlayStyle(idx, val);
    }

    if (system && system.socket_io) {
        system.socket_io.emit("set_property", { idx, prop, val });
    }
}

/**
 * Hàm tổng hợp P&L, Gold, số model Play cùng lịch sử tiền của tất cả model.
 * @param {Array} dataArray - Mảng dữ liệu từ server
 */
function renderOverallTradingSummary(dataArray) {
    if (!Array.isArray(dataArray) || dataArray.length === 0) return;

    const modelCount = dataArray.length;
    const activeCount = dataArray.filter((item) => !!item.isPlay).length;
    const totalGold = dataArray.reduce((sum, item) => sum + Number(item.gold || 0), 0);
    const baseGold = modelCount * 100;
    const totalPnl = totalGold - baseGold;
    const predictionTotal = dataArray.reduce((sum, item) => {
        const history = item.history_tm || [];
        return sum + Number(history.length ? history[history.length - 1] : 0);
    }, 0);

    const maxLength = Math.max(...dataArray.map((item) => (item.history_mm || []).length));
    const pnlHistory = [];
    for (let i = 0; i < maxLength; i++) {
        let combinedGold = 0;
        dataArray.forEach((item) => {
            const history = item.history_mm || [];
            combinedGold += Number(history[Math.min(i, history.length - 1)] || 100);
        });
        pnlHistory.push(combinedGold - baseGold);
    }

    const pnlEl = document.getElementById('overall_pnl');
    const goldEl = document.getElementById('overall_gold');
    const predictionEl = document.getElementById('overall_prediction');
    const countEl = document.getElementById('overall_model_count');

    if (pnlEl) {
        pnlEl.textContent = `${totalPnl >= 0 ? '+' : ''}${formatNumber(totalPnl)}`;
        pnlEl.style.color = totalPnl >= 0 ? '#10b981' : '#f43f5e';
    }
    if (goldEl) goldEl.textContent = formatNumber(totalGold);
    if (predictionEl) {
        predictionEl.textContent = `${predictionTotal >= 0 ? '+' : ''}${formatNumber(predictionTotal)}`;
        predictionEl.style.color = predictionTotal >= 0 ? '#10b981' : '#f43f5e';
    }
    if (countEl) countEl.textContent = `${activeCount}/${modelCount} đang Play`;

    const canvas = document.getElementById('overallPnlChart');
    if (!canvas) return;

    const labels = pnlHistory.map((_, i) => i + 1);
    if (!overallMoneyChartInstance) {
        overallMoneyChartInstance = new Chart(canvas.getContext('2d'), {
            type: 'line',
            data: {
                labels,
                datasets: [{
                    label: 'P&L tổng',
                    data: pnlHistory,
                    borderColor: totalPnl >= 0 ? '#10b981' : '#f43f5e',
                    backgroundColor: totalPnl >= 0 ? 'rgba(16, 185, 129, 0.14)' : 'rgba(244, 63, 94, 0.14)',
                    borderWidth: 2,
                    pointRadius: 0,
                    fill: true,
                    tension: 0.25
                }]
            },
            options: darkChartOptions(false)
        });
    } else {
        const dataset = overallMoneyChartInstance.data.datasets[0];
        overallMoneyChartInstance.data.labels = labels;
        dataset.data = pnlHistory;
        dataset.borderColor = totalPnl >= 0 ? '#10b981' : '#f43f5e';
        dataset.backgroundColor = totalPnl >= 0 ? 'rgba(16, 185, 129, 0.14)' : 'rgba(244, 63, 94, 0.14)';
        overallMoneyChartInstance.update();
    }
}

