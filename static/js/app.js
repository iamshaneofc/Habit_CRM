/**
 * Habit CRM - Frontend Interaction & Visualization Script
 */

let weeklyChart = null;
let categoryChart = null;

// Initialize on page load
document.addEventListener("DOMContentLoaded", () => {
    initWeeklyChart();
    initCategoryChart();
});

// ========================================================
// 1. Chart.js Visualizations
// ========================================================
function initWeeklyChart() {
    const ctx = document.getElementById("weeklyTrendsChart");
    if (!ctx || !INITIAL_DAILY_DATA) return;

    if (weeklyChart) {
        weeklyChart.destroy();
    }

    const labels = INITIAL_DAILY_DATA.map(d => d.day_name);
    const completedCounts = INITIAL_DAILY_DATA.map(d => d.completed_count);
    const percentages = INITIAL_DAILY_DATA.map(d => d.percentage);

    weeklyChart = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: labels,
            datasets: [
                {
                    type: 'bar',
                    label: 'Habits Completed',
                    data: completedCounts,
                    backgroundColor: 'rgba(16, 185, 129, 0.7)',
                    borderColor: '#10b981',
                    borderWidth: 1.5,
                    borderRadius: 6,
                    order: 2
                },
                {
                    type: 'line',
                    label: 'Completion %',
                    data: percentages,
                    borderColor: '#06b6d4',
                    backgroundColor: 'rgba(6, 182, 212, 0.1)',
                    borderWidth: 2,
                    tension: 0.35,
                    fill: false,
                    yAxisID: 'y1',
                    order: 1,
                    pointBackgroundColor: '#06b6d4',
                    pointRadius: 4
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                mode: 'index',
                intersect: false,
            },
            plugins: {
                legend: {
                    labels: {
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 12 }
                    }
                },
                tooltip: {
                    backgroundColor: '#111827',
                    titleColor: '#f8fafc',
                    bodyColor: '#cbd5e1',
                    borderColor: 'rgba(255, 255, 255, 0.1)',
                    borderWidth: 1,
                    padding: 10
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#94a3b8', font: { family: 'Inter' } }
                },
                y: {
                    beginAtZero: true,
                    max: 10,
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { stepSize: 2, color: '#94a3b8' },
                    title: { display: true, text: 'Completed Count', color: '#64748b' }
                },
                y1: {
                    beginAtZero: true,
                    max: 100,
                    position: 'right',
                    grid: { display: false },
                    ticks: { callback: v => `${v}%`, color: '#06b6d4' }
                }
            }
        }
    });
}

function initCategoryChart() {
    const ctx = document.getElementById("categoryDonutChart");
    if (!ctx || !INITIAL_CATEGORY_DATA) return;

    if (categoryChart) {
        categoryChart.destroy();
    }

    const labels = Object.keys(INITIAL_CATEGORY_DATA);
    const data = Object.values(INITIAL_CATEGORY_DATA);

    const palette = [
        '#3b82f6', '#06b6d4', '#8b5cf6', '#10b981', '#f59e0b',
        '#84cc16', '#6366f1', '#ec4899', '#14b8a6', '#f97316'
    ];

    categoryChart = new Chart(ctx, {
        type: 'doughnut',
        data: {
            labels: labels,
            datasets: [{
                data: data,
                backgroundColor: palette.slice(0, labels.length),
                borderColor: '#111827',
                borderWidth: 2,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: 'bottom',
                    labels: {
                        color: '#94a3b8',
                        padding: 12,
                        font: { family: 'Inter', size: 11 },
                        boxWidth: 12
                    }
                },
                tooltip: {
                    backgroundColor: '#111827',
                    titleColor: '#fff',
                    bodyColor: '#cbd5e1',
                    padding: 8
                }
            },
            cutout: '68%'
        }
    });
}

// ========================================================
// 2. Interactive Tick / Toggle Handler
// ========================================================
async function toggleHabit(buttonElement) {
    if (buttonElement.disabled || buttonElement.classList.contains("is-future-btn")) {
        showToast("Future dates cannot be marked complete.");
        return;
    }

    if (buttonElement.dataset.loading === "true") return;
    buttonElement.dataset.loading = "true";

    const habitId = buttonElement.getAttribute("data-habit-id");
    const dateStr = buttonElement.getAttribute("data-date");

    // Optimistic UI state toggle
    const currentlyChecked = buttonElement.classList.contains("is-checked");
    const newChecked = !currentlyChecked;
    
    if (newChecked) {
        buttonElement.classList.add("is-checked");
    } else {
        buttonElement.classList.remove("is-checked");
    }

    try {
        const response = await fetch("/api/habits/toggle", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ habit_id: parseInt(habitId), date: dateStr })
        });

        const data = await response.json();
        if (!response.ok || !data.success) {
            throw new Error(data.detail || "Failed to toggle");
        }

        // Authoritative server state sync
        if (data.completed) {
            buttonElement.classList.add("is-checked");
        } else {
            buttonElement.classList.remove("is-checked");
        }

        // Update streak display
        const streakEl = document.getElementById(`streak-${habitId}`);
        if (streakEl) {
            streakEl.textContent = `${data.current_streak}d`;
        }
        const longestEl = document.getElementById(`longest-streak-${habitId}`);
        if (longestEl && data.longest_streak !== undefined) {
            longestEl.textContent = `/${data.longest_streak}d`;
        }

        // Update row progress
        updateRowProgress(habitId);

        // Update global week progress
        const weekPctEl = document.getElementById("metric-week-pct");
        const weekBarEl = document.getElementById("metric-week-bar");
        if (weekPctEl) weekPctEl.textContent = `${data.overall_week_pct}%`;
        if (weekBarEl) weekBarEl.style.width = `${data.overall_week_pct}%`;

        // Update Chart data asynchronously
        refreshWeeklyChart();
        refreshCategoryChart();

        showToast(data.completed ? "Habit marked complete! 🎉" : "Habit unchecked");

    } catch (err) {
        // Rollback optimistic state on error
        if (currentlyChecked) {
            buttonElement.classList.add("is-checked");
        } else {
            buttonElement.classList.remove("is-checked");
        }
        showToast("Error updating habit: " + err.message);
    } finally {
        buttonElement.dataset.loading = "false";
    }
}

function updateRowProgress(habitId) {
    const row = document.getElementById(`habit-row-${habitId}`);
    if (!row) return;

    const checkedBtns = row.querySelectorAll(".tick-btn.is-checked");
    const count = checkedBtns.length;
    const pct = Math.round((count / 7) * 100);

    const bar = document.getElementById(`row-bar-${habitId}`);
    const textCount = document.getElementById(`row-count-${habitId}`);
    const textWrap = document.getElementById(`row-text-${habitId}`);

    if (bar) bar.style.width = `${pct}%`;
    if (textCount) textCount.textContent = count;
    if (textWrap) textWrap.innerHTML = `<strong>${count}</strong>/7 (${pct}%)`;
}

async function refreshWeeklyChart() {
    if (!weeklyChart) return;
    try {
        const res = await fetch(`/api/charts/weekly-data?week_date=${encodeURIComponent(CURRENT_WEEK_DATE)}`);
        if (!res.ok) throw new Error("Weekly chart fetch failed");
        const data = await res.json();

        weeklyChart.data.labels = data.labels;
        weeklyChart.data.datasets[0].data = data.completed;
        weeklyChart.data.datasets[1].data = data.percentages;
        weeklyChart.update();
    } catch (e) {
        console.warn("API chart refresh failed, falling back to client DOM calculation:", e);
        const dayCounts = [0, 0, 0, 0, 0, 0, 0];
        const rows = document.querySelectorAll(".habit-row");
        const totalHabits = rows.length || 1;

        rows.forEach(r => {
            const btns = r.querySelectorAll(".tick-btn");
            btns.forEach((btn, idx) => {
                if (btn.classList.contains("is-checked") && idx < 7) {
                    dayCounts[idx]++;
                }
            });
        });

        weeklyChart.data.datasets[0].data = dayCounts;
        weeklyChart.data.datasets[1].data = dayCounts.map(c => Math.round((c / totalHabits) * 100));
        weeklyChart.update();
    }
}

async function refreshCategoryChart() {
    if (!categoryChart) return;
    try {
        const monthSelect = document.getElementById("month-select");
        const yearSelect = document.getElementById("year-select");
        const m = monthSelect ? monthSelect.value : "";
        const y = yearSelect ? yearSelect.value : "";

        const res = await fetch(`/api/charts/category-data?month=${m}&year=${y}`);
        if (!res.ok) throw new Error("Category chart fetch failed");
        const json = await res.json();

        const labels = Object.keys(json.categories);
        const data = Object.values(json.categories);
        const palette = [
            '#3b82f6', '#06b6d4', '#8b5cf6', '#10b981', '#f59e0b',
            '#84cc16', '#6366f1', '#ec4899', '#14b8a6', '#f97316'
        ];

        categoryChart.data.labels = labels;
        categoryChart.data.datasets[0].data = data;
        categoryChart.data.datasets[0].backgroundColor = palette.slice(0, labels.length);
        categoryChart.update();
    } catch (e) {
        console.warn("Category chart refresh error:", e);
    }
}

// ========================================================
// 3. Month & Week Filters
// ========================================================
function onDateFilterChange() {
    const monthSelect = document.getElementById("month-select");
    const yearSelect = document.getElementById("year-select");
    const monthNum = monthSelect ? monthSelect.value : (new Date().getMonth() + 1);
    const yearNum = yearSelect ? yearSelect.value : (new Date().getFullYear());
    window.location.href = `/?month=${monthNum}&year=${yearNum}`;
}

function onMonthChange(monthNum) {
    onDateFilterChange();
}

// ========================================================
// 4. Habit Modals (Add, Edit, Archive, Restore, Reset)
// ========================================================
function openHabitModal() {
    document.getElementById("modal-title").textContent = "Add New Habit";
    document.getElementById("form-habit-id").value = "";
    document.getElementById("form-habit-name").value = "";
    document.getElementById("form-habit-name").style.borderColor = "";
    document.getElementById("form-habit-category").value = "Fitness";
    document.getElementById("form-habit-icon").value = "🎯";
    document.getElementById("form-habit-color").value = "#10b981";
    document.getElementById("form-habit-target").value = "1";
    document.getElementById("form-habit-desc").value = "";
    applyScheduleToForm({ schedule_type: "daily", schedule_days: [], weekly_target: 3 });
    const fw = document.getElementById("freeze-wrap");
    if (fw) fw.style.display = "none";
    document.getElementById("habit-modal").style.display = "flex";
    setTimeout(() => {
        const input = document.getElementById("form-habit-name");
        if (input) input.focus();
    }, 50);
}

function openEditModal(id, name, category, desc, icon, color, dailyTarget) {
    document.getElementById("modal-title").textContent = "Edit Habit";
    document.getElementById("form-habit-id").value = id;
    document.getElementById("form-habit-name").value = name;
    document.getElementById("form-habit-name").style.borderColor = "";
    document.getElementById("form-habit-category").value = category;
    document.getElementById("form-habit-icon").value = icon;
    document.getElementById("form-habit-color").value = color;
    document.getElementById("form-habit-target").value = dailyTarget || 1;
    document.getElementById("form-habit-desc").value = desc;
    const cached = (window.HABIT_CACHE || {})[String(id)] || {};
    applyScheduleToForm(cached);
    const fw = document.getElementById("freeze-wrap");
    if (fw) fw.style.display = "block";
    refreshFreezeInfo(id);
    document.getElementById("habit-modal").style.display = "flex";
    setTimeout(() => {
        const input = document.getElementById("form-habit-name");
        if (input) input.focus();
    }, 50);
}

function closeHabitModal() {
    document.getElementById("habit-modal").style.display = "none";
}

async function handleHabitSubmit(event) {
    event.preventDefault();
    const id = document.getElementById("form-habit-id").value;
    const nameInput = document.getElementById("form-habit-name");
    const name = nameInput.value.trim();
    const category = document.getElementById("form-habit-category").value;
    const icon = document.getElementById("form-habit-icon").value.trim() || "🎯";
    const color = document.getElementById("form-habit-color").value;
    const dailyTarget = parseInt(document.getElementById("form-habit-target").value) || 1;
    const desc = document.getElementById("form-habit-desc").value.trim();
    const saveBtn = document.getElementById("modal-save-btn");

    if (!name) {
        nameInput.focus();
        nameInput.style.borderColor = "#ef4444";
        showToast("Please enter a habit name.");
        return;
    }
    nameInput.style.borderColor = "";

    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";
    }

    try {
        let res;
        const payload = {
            name,
            category,
            icon,
            color,
            daily_target: dailyTarget,
            description: desc,
            ...readScheduleFromForm()
        };

        if (id) {
            // Update
            res = await fetch(`/api/habits/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        } else {
            // Create
            res = await fetch("/api/habits", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        }

        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Operation failed");

        closeHabitModal();
        showToast(id ? "Habit updated!" : "Habit created!");
        setTimeout(() => window.location.reload(), 300);

    } catch (err) {
        showToast("Error: " + err.message);
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Save Habit";
        }
    }
}

async function archiveHabit(id, name) {
    if (!confirm(`Are you sure you want to archive "${name}"?\nPast logs and stats will be preserved.`)) return;

    try {
        const res = await fetch(`/api/habits/${id}/archive`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to archive habit");
        showToast("Habit archived (history preserved)");
        const row = document.getElementById(`habit-row-${id}`);
        if (row) row.remove();
        setTimeout(() => window.location.reload(), 400);
    } catch (err) {
        showToast("Error: " + err.message);
    }
}

async function deleteHabit(id, name) {
    archiveHabit(id, name);
}

function openManageModal() {
    const modal = document.getElementById("manage-modal");
    if (modal) modal.style.display = "flex";
    loadManageHabits();
}

function closeManageModal() {
    const modal = document.getElementById("manage-modal");
    if (modal) modal.style.display = "none";
}

async function loadManageHabits() {
    const listEl = document.getElementById("manage-habits-list") || document.getElementById("archived-habits-list");
    if (!listEl) return;
    listEl.innerHTML = '<span style="font-size: 0.8rem; color: #94a3b8;">Loading focus tracks...</span>';

    try {
        const [habitsRes, archivedRes] = await Promise.all([
            fetch("/api/habits"),
            fetch("/api/habits/archived")
        ]);
        const activeHabits = habitsRes.ok ? await habitsRes.json() : [];
        window.HABIT_CACHE = window.HABIT_CACHE || {};
        activeHabits.forEach(h => { window.HABIT_CACHE[String(h.id)] = h; });
        const archivedHabits = archivedRes.ok ? await archivedRes.json() : [];

        let html = '<div style="margin-bottom: 1rem;"><strong style="font-size: 0.8rem; color: #10b981; text-transform: uppercase; letter-spacing: 0.05em;">Active Focus Tracks (' + activeHabits.length + ')</strong></div>';

        if (activeHabits.length === 0) {
            html += '<p style="font-size: 0.8rem; color: #94a3b8;">No active tracks found.</p>';
        } else {
            html += activeHabits.map(h => manageHabitItemHtml(h, false)).join("");
        }

        if (archivedHabits.length > 0) {
            html += '<div style="margin: 1.25rem 0 0.5rem;"><strong style="font-size: 0.8rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em;">Archived Tracks (' + archivedHabits.length + ')</strong></div>';
            html += archivedHabits.map(h => manageHabitItemHtml(h, true)).join("");
        }

        listEl.innerHTML = html;
    } catch (err) {
        listEl.innerHTML = `<span style="font-size: 0.8rem; color: #ef4444;">Error: ${escapeHtml(err.message)}</span>`;
    }
}

async function loadArchivedHabits() {
    loadManageHabits();
}

async function restoreHabit(id, name) {
    try {
        const res = await fetch(`/api/habits/${id}/restore`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to restore habit");
        showToast(`Habit "${name}" restored!`);
        setTimeout(() => window.location.reload(), 400);
    } catch (err) {
        showToast("Error: " + err.message);
    }
}

async function deletePermanently(id, name) {
    if (!confirm(`Permanently delete "${name}"?\nWarning: This will permanently delete all historical logs for this habit.`)) return;
    try {
        const res = await fetch(`/api/habits/${id}?permanent=true`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to permanently delete");
        showToast(`Habit "${name}" deleted permanently.`);
        loadArchivedHabits();
    } catch (err) {
        showToast("Error: " + err.message);
    }
}

async function resetDefaultHabits() {
    if (!confirm("This will reset all habits to the 10 default habits. Continue?")) return;
    try {
        const res = await fetch("/api/habits/reset-defaults", { method: "POST" });
        if (!res.ok) throw new Error("Reset failed");
        showToast("Reset to 10 default habits!");
        closeManageModal();
        setTimeout(() => window.location.reload(), 500);
    } catch (e) {
        showToast("Failed to reset habits");
    }
}

// ========================================================
// 5. Toast System
// ========================================================
let toastTimer = null;
function showToast(message) {
    let toast = document.getElementById("toast") || document.getElementById("toast-banner");
    if (!toast) {
        toast = document.createElement("div");
        toast.id = "toast";
        toast.className = "toast";
        document.body.appendChild(toast);
    }

    toast.textContent = message;
    toast.classList.add("show");
    toast.style.display = "block";

    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
        toast.classList.remove("show");
        setTimeout(() => {
            if (!toast.classList.contains("show")) {
                toast.style.display = "none";
            }
        }, 300);
    }, 2800);
}

// ========================================================
// 6. Habit Log Reflection Notes
// ========================================================
function openNoteModal(habitId, habitName, dateStr) {
    document.getElementById("note-habit-id").value = habitId;
    document.getElementById("note-date").value = dateStr;
    document.getElementById("note-modal-title").textContent = `Note — ${habitName}`;
    document.getElementById("note-modal-subtitle").textContent = `Log reflection for ${dateStr}`;
    
    const tickBtn = document.getElementById(`tick-${habitId}-${dateStr}`);
    const existingNote = tickBtn ? (tickBtn.getAttribute("data-notes") || "") : "";
    document.getElementById("form-note-text").value = existingNote;
    document.getElementById("note-modal").style.display = "flex";
    setTimeout(() => {
        const textInput = document.getElementById("form-note-text");
        if (textInput) textInput.focus();
    }, 50);
}

function closeNoteModal() {
    document.getElementById("note-modal").style.display = "none";
}

async function handleNoteSubmit(event) {
    event.preventDefault();
    const habitId = document.getElementById("note-habit-id").value;
    const dateStr = document.getElementById("note-date").value;
    const notes = document.getElementById("form-note-text").value.trim();
    const saveBtn = document.getElementById("note-save-btn");

    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";
    }

    try {
        const res = await fetch("/api/habits/notes", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ habit_id: parseInt(habitId), date: dateStr, notes })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to save note");

        // Update UI attributes
        const tickBtn = document.getElementById(`tick-${habitId}-${dateStr}`);
        if (tickBtn) {
            tickBtn.setAttribute("data-notes", notes);
        }
        const noteBtn = document.getElementById(`note-btn-${habitId}-${dateStr}`);
        if (noteBtn) {
            if (notes) {
                noteBtn.classList.add("has-note");
                noteBtn.title = `Note: ${notes}`;
            } else {
                noteBtn.classList.remove("has-note");
                noteBtn.title = "Add reflection note";
            }
        }

        // Also sync to /api/notes so it appears in the Notes tab
        if (notes) {
            try {
                fetch("/api/notes", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        title: `${document.getElementById("note-modal-title").textContent.replace("Note — ", "")} Reflection`,
                        content: notes,
                        date: dateStr,
                        habit_id: parseInt(habitId) || null,
                        tag: "Reflection"
                    })
                }).catch(() => {});
            } catch (e) {}
        }

        closeNoteModal();
        showToast(notes ? "Note saved! 📝" : "Note cleared.");
    } catch (err) {
        showToast("Error saving note: " + err.message);
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Save Note";
        }
    }
}

// ========================================================
// 7. Demo Account Management
// ========================================================
async function resetDemoData() {
    const btn = document.getElementById("btn-reset-demo");
    const originalText = btn ? btn.textContent : "🔄 Reset Demo Data";
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Resetting...";
    }
    try {
        const res = await fetch("/api/auth/reset-demo", { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Reset failed");
        showToast("Demo data refreshed to showcase state! ⚡");
        setTimeout(() => window.location.reload(), 700);
    } catch (err) {
        showToast("Error: " + err.message);
        if (btn) {
            btn.disabled = false;
            btn.textContent = originalText;
        }
    }
}

// Global modal listeners: Escape key to close, click backdrop to close
document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
        closeHabitModal();
        closeManageModal();
        closeNoteModal();
    }
});

document.addEventListener("click", (e) => {
    if (e.target && e.target.classList.contains("modal-backdrop")) {
        e.target.style.display = "none";
    }
});


// ========================================================
// 8. FOCUS OS Visual Charts & Interactive Handlers
// ========================================================
let dailyProdChart = null;
let cumulativeChart = null;

function initFocusOSCharts() {
    initDailyProductivityChart();
    initCumulativeChart();
}

function initDailyProductivityChart() {
    const ctx = document.getElementById("dailyProductivityBarChart");
    if (!ctx) return;

    if (dailyProdChart) {
        dailyProdChart.destroy();
    }

    let labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    let values = [0, 0, 0, 0, 0, 0, 0];

    if (typeof INITIAL_DAILY_BARS !== "undefined" && Array.isArray(INITIAL_DAILY_BARS) && INITIAL_DAILY_BARS.length > 0) {
        labels = INITIAL_DAILY_BARS.map(d => d.day);
        values = INITIAL_DAILY_BARS.map(d => d.val);
    } else if (typeof INITIAL_DAILY_DATA !== "undefined" && Array.isArray(INITIAL_DAILY_DATA) && INITIAL_DAILY_DATA.length > 0) {
        labels = INITIAL_DAILY_DATA.map(d => d.day_name);
        values = INITIAL_DAILY_DATA.map(d => d.hours !== undefined ? d.hours : d.completed_count);
    }

    dailyProdChart = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: labels,
            datasets: [{
                data: values,
                backgroundColor: function(context) {
                    const chart = context.chart;
                    const {ctx, chartArea} = chart;
                    if (!chartArea) return '#10b981';
                    const gradient = ctx.createLinearGradient(0, chartArea.bottom, 0, chartArea.top);
                    gradient.addColorStop(0, '#06b6d4');
                    gradient.addColorStop(1, '#10b981');
                    return gradient;
                },
                borderRadius: 5,
                borderSkipped: false,
                barPercentage: 0.52
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        label: (ctx) => `${ctx.raw}h logged`
                    }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { color: '#64748b', font: { family: 'Inter', size: 10 } }
                },
                y: {
                    beginAtZero: true,
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { display: false }
                }
            }
        }
    });
}

function initCumulativeChart() {
    const ctx = document.getElementById("cumulativeProgressChart");
    if (!ctx) return;

    if (cumulativeChart) {
        cumulativeChart.destroy();
    }

    const labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    const rows = document.querySelectorAll(".focus-habit-row, .focus-habit-tr");
    const datasets = [];
    const defaultColors = ['#10b981', '#38bdf8', '#8b5cf6', '#f59e0b', '#84cc16', '#ec4899'];

    rows.forEach((row, rIdx) => {
        if (rIdx >= 5) return;
        const nameEl = row.querySelector(".domain-label");
        const name = nameEl ? nameEl.textContent.trim() : `Habit ${rIdx + 1}`;
        const chips = row.querySelectorAll(".hour-chip");
        let sum = 0;
        const cumData = [];
        chips.forEach(chip => {
            const hrs = parseFloat(chip.getAttribute("data-hours")) || 0;
            sum += hrs;
            cumData.push(parseFloat(sum.toFixed(1)));
        });

        const dot = row.querySelector(".domain-dot");
        const color = (dot && dot.style.backgroundColor) ? dot.style.backgroundColor : defaultColors[rIdx % defaultColors.length];

        datasets.push({
            label: name,
            data: cumData.length === 7 ? cumData : [0, 0, 0, 0, 0, 0, 0],
            borderColor: color,
            borderWidth: 2,
            tension: 0.35,
            pointRadius: 0
        });
    });

    if (datasets.length === 0) {
        datasets.push({
            label: 'No Habits',
            data: [0, 0, 0, 0, 0, 0, 0],
            borderColor: '#10b981',
            borderWidth: 2
        });
    }

    cumulativeChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: datasets
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#64748b', font: { family: 'Inter', size: 9 } }
                },
                y: {
                    beginAtZero: true,
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#64748b', font: { family: 'Inter', size: 9 }, stepSize: 2 }
                }
            }
        }
    });
}

function setFocusTab(btn, tab) {
    document.querySelectorAll(".focus-tab-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    showToast(`Switched to ${btn.textContent} view ⚡`);
}

function toggleGoalItem(el) {
    el.classList.toggle("checked");
    const circle = el.querySelector(".goal-circle");
    if (el.classList.contains("checked")) {
        circle.textContent = "✔";
        showToast("Goal marked complete!");
    } else {
        circle.textContent = "○";
    }
}

async function updateHeatmapCell(dateStr) {
    try {
        const res = await fetch("/api/analytics/heatmap?weeks=32");
        if (!res.ok) return;
        const data = await res.json();
        if (!data || !data.weeks) return;
        for (const week of data.weeks) {
            for (const cell of week) {
                if (cell.date === dateStr) {
                    const el = document.querySelector(`.gh-cell[data-date="${dateStr}"]`);
                    if (el) {
                        el.className = `gh-cell level-${cell.level}`;
                        el.setAttribute("title", cell.tooltip);
                        el.setAttribute("data-completed", cell.completed);
                        el.setAttribute("data-hours", cell.hours);
                        el.setAttribute("data-pct", cell.percentage);
                    }
                    return;
                }
            }
        }
    } catch (e) {
        console.warn("Heatmap update", e);
    }
}

async function toggleFocusCell(btn, event) {
    if (event) { openHourDropdown(btn, event); return; }
    const habitId = btn.getAttribute("data-habit-id");
    const dateStr = btn.getAttribute("data-date");
    let currentHours = parseInt(btn.getAttribute("data-hours")) || 0;
    
    // Cycle hours: 0 -> 2 -> 4 -> 6 -> 8 -> 10 -> 0 (cleanly handling any starting value)
    const sequence = [0, 2, 4, 6, 8, 10];
    let nextIdx = 1;
    let foundIdx = sequence.indexOf(currentHours);
    if (foundIdx !== -1) {
        nextIdx = (foundIdx + 1) % sequence.length;
    } else {
        nextIdx = sequence.findIndex(h => h > currentHours);
        if (nextIdx === -1) nextIdx = 0;
    }
    let newHours = sequence[nextIdx];

    btn.setAttribute("data-hours", newHours);
    const chipText = btn.querySelector(".chip-text");
    if (chipText) chipText.textContent = `${newHours}h`;

    btn.className = `hour-chip ${newHours === 0 ? 'chip-zero' : 'chip-active chip-h-' + newHours}`;

    try {
        const result = await postCheckinWithOffline({
            habit_id: parseInt(habitId),
            date: dateStr,
            value: newHours
        });
        if (result.queued) {
            showToast("Saved offline - it will sync when you're back online");
            return;
        }
        const res = result.res;
        const data = result.data;
        if (!res.ok) throw new Error(data.detail || "Sync failed");

        btn.setAttribute("data-completed", data.completed ? "true" : "false");
        btn.setAttribute("data-hours", data.value);
        if (chipText) chipText.textContent = `${data.value}h`;
        btn.className = `hour-chip ${data.value === 0 ? 'chip-zero' : 'chip-active chip-h-' + data.value}`;

        const pctEl = document.getElementById("metric-week-pct");
        if (pctEl && data.overall_week_pct !== undefined) {
            pctEl.textContent = `${data.overall_week_pct}%`;
        }
        const streakEl = document.getElementById("metric-best-streak");
        if (streakEl && data.current_streak !== undefined) {
            streakEl.textContent = `${data.current_streak} Days`;
        }

        // Live update heatmap cell and cumulative chart
        updateHeatmapCell(dateStr);
        initCumulativeChart();

        showToast(newHours > 0 ? `Logged ${newHours}h for ${dateStr}!` : "Cleared day logs");
    } catch (err) {
        showToast("Sync error: " + err.message);
    }
}

document.addEventListener("DOMContentLoaded", () => {
    initFocusOSCharts();
});


// ========================================================
// FOCUS OS: HOUR SELECTION DROPDOWN (0 - 10h) & USER GOALS
// ========================================================
let activeHourPopover = null;

function closeHourDropdown() {
    if (activeHourPopover) {
        activeHourPopover.remove();
        activeHourPopover = null;
    }
}

document.addEventListener("click", function(e) {
    if (!e.target.closest(".hour-dropdown-popover") && !e.target.closest(".hour-chip")) {
        closeHourDropdown();
    }
});

document.addEventListener("keydown", function(e) {
    if (e.key === "Escape") closeHourDropdown();
});

function openHourDropdown(btn, event) {
    if (event) {
        event.stopPropagation();
        event.preventDefault();
    }
    
    // Toggle close if clicking same active button
    if (activeHourPopover && activeHourPopover._targetBtn === btn) {
        closeHourDropdown();
        return;
    }
    closeHourDropdown();

    const currentHours = parseInt(btn.getAttribute("data-hours")) || 0;
    
    const popover = document.createElement("div");
    popover.className = "hour-dropdown-popover";
    popover._targetBtn = btn;
    
    // Clear / 0h option
    const zeroBtn = document.createElement("button");
    zeroBtn.type = "button";
    zeroBtn.className = "hour-opt-btn opt-zero" + (currentHours === 0 ? " opt-active" : "");
    zeroBtn.innerHTML = "<span>✕</span> Clear (0h)";
    zeroBtn.onclick = (e) => {
        e.stopPropagation();
        selectHourValue(btn, 0);
        closeHourDropdown();
    };
    popover.appendChild(zeroBtn);

    // 1h to 10h options
    for (let h = 1; h <= 10; h++) {
        const optBtn = document.createElement("button");
        optBtn.type = "button";
        optBtn.className = "hour-opt-btn" + (currentHours === h ? " opt-active" : "");
        optBtn.textContent = `${h}h`;
        optBtn.onclick = (e) => {
            e.stopPropagation();
            selectHourValue(btn, h);
            closeHourDropdown();
        };
        popover.appendChild(optBtn);
    }

    // Divider + Note Option
    const divider = document.createElement("div");
    divider.style.borderTop = "1px solid rgba(255,255,255,0.08)";
    divider.style.margin = "4px 0";
    popover.appendChild(divider);

    const noteBtn = document.createElement("button");
    noteBtn.type = "button";
    noteBtn.className = "hour-opt-btn";
    noteBtn.style.color = "#38bdf8";
    noteBtn.innerHTML = "<span>📝</span> Log Session Note";
    noteBtn.onclick = (e) => {
        e.stopPropagation();
        closeHourDropdown();
        const habitId = btn.getAttribute("data-habit-id");
        const dateStr = btn.getAttribute("data-date");
        const habitTitle = btn.getAttribute("title") || "Habit";
        if (typeof openNoteModal === "function") {
            openNoteModal(habitId, habitTitle, dateStr);
        } else {
            window.location.href = `/notes?date=${dateStr}`;
        }
    };
    popover.appendChild(noteBtn);

    document.body.appendChild(popover);
    activeHourPopover = popover;

    // Position popover relative to button
    const rect = btn.getBoundingClientRect();
    const popHeight = 150;
    const popWidth = 168;
    
    let top = rect.bottom + window.scrollY + 4;
    let left = rect.left + window.scrollX + (rect.width / 2) - (popWidth / 2);

    if (rect.bottom + popHeight > window.innerHeight) {
        top = rect.top + window.scrollY - popHeight - 4;
    }
    if (left + popWidth > window.innerWidth - 10) {
        left = window.innerWidth - popWidth - 10;
    }
    if (left < 10) left = 10;

    popover.style.top = `${top}px`;
    popover.style.left = `${left}px`;
}

async function selectHourValue(btn, newHours) {
    const habitId = btn.getAttribute("data-habit-id");
    const dateStr = btn.getAttribute("data-date");

    btn.setAttribute("data-hours", newHours);
    const chipText = btn.querySelector(".chip-text");
    if (chipText) chipText.textContent = `${newHours}h`;

    btn.className = `hour-chip ${newHours === 0 ? 'chip-zero' : 'chip-active chip-h-' + newHours}`;

    try {
        const result = await postCheckinWithOffline({
            habit_id: parseInt(habitId),
            date: dateStr,
            value: newHours
        });
        if (result.queued) {
            showToast("Saved offline - it will sync when you're back online");
            return;
        }
        const res = result.res;
        const data = result.data;
        if (!res.ok) throw new Error(data.detail || "Sync failed");

        btn.setAttribute("data-completed", data.completed ? "true" : "false");
        btn.setAttribute("data-hours", data.value);
        if (chipText) chipText.textContent = `${data.value}h`;
        btn.className = `hour-chip ${data.value === 0 ? 'chip-zero' : 'chip-active chip-h-' + data.value}`;

        const pctEl = document.getElementById("metric-week-pct");
        if (pctEl && data.overall_week_pct !== undefined) {
            pctEl.textContent = `${data.overall_week_pct}%`;
        }
        const streakEl = document.getElementById("metric-best-streak");
        if (streakEl && data.current_streak !== undefined) {
            streakEl.textContent = `${data.current_streak} Days`;
        }

        updateHeatmapCell(dateStr);
        initCumulativeChart();

        showToast(newHours > 0 ? `Logged ${newHours}h for ${dateStr}!` : `Cleared logs for ${dateStr}`);
    } catch (err) {
        showToast("Sync error: " + err.message);
    }
}

// User-Customizable 5 Goals with Emoji & Color
const DEFAULT_USER_GOALS = [
    { id: 1, emoji: "🎯", color: "#10b981", text: "Sprint 4 Delivery", checked: true },
    { id: 2, emoji: "🚀", color: "#38bdf8", text: "Deploy RAG LLM Microservice", checked: false },
    { id: 3, emoji: "📚", color: "#8b5cf6", text: "Read 50 Pages System Design", checked: false },
    { id: 4, emoji: "💪", color: "#f59e0b", text: "4x Weekly Strength Training", checked: false },
    { id: 5, emoji: "🧘", color: "#ec4899", text: "10m Daily Mindfulness & Sleep", checked: false }
];

function loadUserGoals() {
    try {
        const saved = localStorage.getItem("focus_os_user_goals_v2");
        return saved ? JSON.parse(saved) : DEFAULT_USER_GOALS;
    } catch (e) {
        return DEFAULT_USER_GOALS;
    }
}

function saveUserGoalsList(goals) {
    try {
        localStorage.setItem("focus_os_user_goals_v2", JSON.stringify(goals));
    } catch (e) {}
    // Background sync to backend API
    try {
        fetch("/api/settings/weekly-goals", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ weekly_goals: goals })
        }).catch(() => {});
    } catch (e) {}
}

function toggleDomainCardMenu(event, index) {
    if (event) event.stopPropagation();
    document.querySelectorAll(".domain-dropdown-menu").forEach(m => {
        if (m.id !== `domain-menu-${index}`) m.style.display = "none";
    });
    const menu = document.getElementById(`domain-menu-${index}`);
    if (menu) {
        menu.style.display = menu.style.display === "block" ? "none" : "block";
    }
}

function renderUserGoals() {
    const container = document.getElementById("user-goals-list");
    if (!container) return;
    const goals = loadUserGoals();
    container.innerHTML = "";

    goals.forEach(g => {
        const row = document.createElement("div");
        row.className = "user-goal-row" + (g.checked ? " checked" : "");
        row.innerHTML = goalRowHtml(g);
        container.appendChild(row);
    });
}

function toggleUserGoalCheck(id) {
    const goals = loadUserGoals();
    const g = goals.find(x => x.id === id);
    if (g) {
        g.checked = !g.checked;
        saveUserGoalsList(goals);
        renderUserGoals();
        showToast(g.checked ? `Completed: ${g.text} 🎯` : `Pending: ${g.text}`);
    }
}

function updateGoalText(id, el) {
    const goals = loadUserGoals();
    const g = goals.find(x => x.id === id);
    if (g) {
        g.text = el.textContent.trim() || `Goal ${id}`;
        saveUserGoalsList(goals);
        showToast("Goal saved!");
    }
}

function updateGoalColor(id, newColor) {
    const goals = loadUserGoals();
    const g = goals.find(x => x.id === id);
    if (g) {
        g.color = newColor;
        saveUserGoalsList(goals);
        renderUserGoals();
    }
}

function promptEditGoalEmoji(id) {
    const goals = loadUserGoals();
    const g = goals.find(x => x.id === id);
    if (g) {
        const nextEmojis = ["🎯", "🚀", "📚", "💪", "🧘", "⚡", "🔥", "🏆", "🧠", "💼"];
        const currIdx = nextEmojis.indexOf(g.emoji);
        g.emoji = nextEmojis[(currIdx + 1) % nextEmojis.length];
        saveUserGoalsList(goals);
        renderUserGoals();
    }
}

// ========================================================
// FOCUS OS: THEME SWITCHER (Light / Dark Mode)
// ========================================================
function initTheme() {
    const saved = localStorage.getItem('focus_os_theme') || 'dark';
    setTheme(saved, false);
}

function setTheme(theme, notify = true) {
    document.documentElement.setAttribute('data-theme', theme);
    if (document.body) {
        if (theme === 'light') {
            document.body.classList.add('theme-light');
        } else {
            document.body.classList.remove('theme-light');
        }
    }
    localStorage.setItem('focus_os_theme', theme);
    const icon = document.querySelector('.theme-icon-indicator');
    if (icon) {
        icon.textContent = theme === 'light' ? '🌙' : '☀️';
    }
    const btn = document.getElementById('theme-toggle-btn');
    if (btn) {
        btn.title = theme === 'light' ? 'Switch to Dark Mode (🌙)' : 'Switch to Light Mode (☀️)';
    }
    if (typeof initFocusOSCharts === 'function') {
        initFocusOSCharts();
    }
    if (notify && typeof showToast === 'function') {
        showToast(`Switched to ${theme === 'light' ? 'Light' : 'Dark'} Mode ${theme === 'light' ? '☀️' : '🌙'}`);
    }
}

function toggleTheme() {
    const current = document.documentElement.getAttribute('data-theme') || 'dark';
    setTheme(current === 'dark' ? 'light' : 'dark', true);
}

// ========================================================
// FOCUS OS: EDIT WEEKLY GOALS MODAL DIALOG
// ========================================================
let activeEditingGoalIdx = 0;

function escapeHtml(str) {
    if (str === null || str === undefined || str === false) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// Only allow real CSS hex colours inside style="" / value="" attributes.
function safeColor(value, fallback) {
    return /^#[0-9a-fA-F]{3,8}$/.test(String(value || '')) ? value : (fallback || '#10b981');
}

// ---- Pure HTML builders (every user-controlled value is escaped; no names inside inline JS) ----
function manageHabitItemHtml(h, archived) {
    const id = Number(h.id);
    const name = escapeHtml(h.name);
    const icon = escapeHtml(h.icon || '🎯');
    const dataAttrs = `data-id="${id}" data-name="${name}"`;
    if (archived) {
        return `
                <div class="manage-habit-item" style="display: flex; align-items: center; justify-content: space-between; padding: 0.45rem 0.6rem; margin-bottom: 0.35rem; background: rgba(255,255,255,0.02); border-radius: 8px; border: 1px solid rgba(255,255,255,0.04);">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <span style="opacity: 0.6;">${icon}</span>
                        <strong style="font-size: 0.85rem; color: #94a3b8;">${name}</strong>
                    </div>
                    <div style="display: flex; gap: 0.35rem;">
                        <button type="button" class="btn btn-sm btn-outline" ${dataAttrs} onclick="restoreHabit(this.dataset.id, this.dataset.name)" title="Restore Track">↩️ Restore</button>
                        <button type="button" class="btn btn-sm btn-danger" ${dataAttrs} onclick="deletePermanently(this.dataset.id, this.dataset.name)" title="Permanently Delete">🗑️ Delete</button>
                    </div>
                </div>
            `;
    }
    return `
                <div class="manage-habit-item" style="display: flex; align-items: center; justify-content: space-between; padding: 0.45rem 0.6rem; margin-bottom: 0.35rem; background: rgba(255,255,255,0.03); border-radius: 8px; border: 1px solid rgba(255,255,255,0.06);">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <span style="font-size: 1.05rem;">${icon}</span>
                        <div>
                            <strong style="font-size: 0.85rem; color: #fff;">${name}</strong>
                            <div style="font-size: 0.7rem; color: #94a3b8; display: flex; gap: 0.4rem; align-items: center; margin-top: 1px;">
                                <span style="background: rgba(16,185,129,0.15); color: #10b981; padding: 1px 5px; border-radius: 4px;">${escapeHtml(h.category)}</span>
                                <span>Target: ${Number(h.daily_target) || 8}h/wk</span>
                            </div>
                        </div>
                    </div>
                    <div style="display: flex; gap: 0.35rem;">
                        <button type="button" class="btn btn-sm btn-outline" data-id="${id}" onclick="openEditModalById(this.dataset.id)" title="Edit Track">✏️ Edit</button>
                        <button type="button" class="btn btn-sm btn-outline" ${dataAttrs} onclick="archiveHabit(this.dataset.id, this.dataset.name)" title="Archive track">📦 Archive</button>
                    </div>
                </div>
            `;
}

function openEditModalById(id) {
    const h = (window.HABIT_CACHE || {})[String(id)];
    if (!h) { showToast("Could not load that habit. Please refresh."); return; }
    openEditModal(Number(h.id), h.name, h.category, h.description || '', h.icon || '🎯', safeColor(h.color), Number(h.daily_target) || 8);
}

function goalRowHtml(g) {
    const color = safeColor(g.color);
    return `
            <button type="button" class="goal-check-btn" onclick="toggleUserGoalCheck(${Number(g.id)})">${g.checked ? "✔" : "○"}</button>
            <span class="goal-emoji-pill" style="border-color: ${color}44; background: ${color}15;" onclick="promptEditGoalEmoji(${Number(g.id)})">${escapeHtml(g.emoji)}</span>
            <span class="goal-text" contenteditable="true" spellcheck="false" onblur="updateGoalText(${Number(g.id)}, this)">${escapeHtml(g.text)}</span>
            <input type="color" class="goal-color-picker" value="${color}" onchange="updateGoalColor(${Number(g.id)}, this.value)" title="Change color">
        `;
}

function notificationItemHtml(n) {
    return `
            <div class="focus-notification-item">
                <span class="notification-icon-box">${escapeHtml(n.icon || '🔔')}</span>
                <div class="notification-text-content">
                    <div class="notification-item-title">${escapeHtml(n.title)}</div>
                    <div class="notification-item-msg">${escapeHtml(n.message)}</div>
                    <div class="notification-item-time">${n.timestamp ? escapeHtml(String(n.timestamp).slice(0, 16).replace('T', ' ')) : ''}</div>
                </div>
            </div>
        `;
}

function noteSummaryItemHtml(n) {
    return `
                            <div style="background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.06); border-radius: 6px; padding: 0.4rem 0.6rem;">
                                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 2px;">
                                    <strong style="font-size: 0.78rem; color: #ffffff;">${escapeHtml(n.title)}</strong>
                                    ${n.tag ? `<span style="font-size: 0.65rem; background: rgba(16,185,129,0.15); color: #10b981; padding: 1px 5px; border-radius: 4px;">#${escapeHtml(n.tag)}</span>` : ''}
                                </div>
                                <div style="font-size: 0.72rem; color: #cbd5e1; max-height: 48px; overflow: hidden; text-overflow: ellipsis; line-height: 1.35;">${escapeHtml(n.content)}</div>
                            </div>
                        `;
}

function openGoalsModal() {
    const modal = document.getElementById('goals-modal');
    if (!modal) return;
    const goals = loadUserGoals();
    const container = document.getElementById('goals-modal-inputs');
    if (container) {
        container.innerHTML = goals.map((g, idx) => `
            <div class="goal-edit-row" data-goal-id="${g.id}">
                <span class="goal-edit-idx">${idx + 1}.</span>
                <button type="button" class="goal-edit-emoji-btn" id="modal-goal-emoji-${idx}" onclick="cycleGoalModalEmoji(${idx})" title="Click to cycle emoji">${escapeHtml(g.emoji)}</button>
                <input type="text" class="goal-edit-text-input" id="modal-goal-text-${idx}" value="${escapeHtml(g.text)}" placeholder="Enter goal priority..." maxlength="80">
                <input type="color" class="goal-edit-color" id="modal-goal-color-${idx}" value="${safeColor(g.color)}" title="Accent color">
                <label style="display:inline-flex; align-items:center; gap:4px; font-size:0.74rem; color:var(--text-muted, #94a3b8); cursor:pointer;" title="Toggle completed">
                    <input type="checkbox" id="modal-goal-chk-${idx}" ${g.checked ? 'checked' : ''}>
                    <span>Done</span>
                </label>
            </div>
        `).join('');
    }
    modal.style.display = 'flex';
}

function closeGoalsModal() {
    const modal = document.getElementById('goals-modal');
    if (modal) modal.style.display = 'none';
}

function cycleGoalModalEmoji(idx) {
    activeEditingGoalIdx = idx;
    const btn = document.getElementById(`modal-goal-emoji-${idx}`);
    if (!btn) return;
    const emojis = ["🎯", "🚀", "📚", "💪", "🧘", "⚡", "🔥", "🏆", "🧠", "💼", "💻", "📈", "🎨", "🔬"];
    const curr = btn.textContent.trim();
    const nextIdx = (emojis.indexOf(curr) + 1) % emojis.length;
    btn.textContent = emojis[nextIdx];
}

function applyPresetEmoji(emoji) {
    const btn = document.getElementById(`modal-goal-emoji-${activeEditingGoalIdx}`);
    if (btn) {
        btn.textContent = emoji;
    }
}

function handleGoalsModalSave(e) {
    if (e) e.preventDefault();
    const goals = [];
    for (let i = 0; i < 5; i++) {
        const emojiEl = document.getElementById(`modal-goal-emoji-${i}`);
        const textEl = document.getElementById(`modal-goal-text-${i}`);
        const colorEl = document.getElementById(`modal-goal-color-${i}`);
        const chkEl = document.getElementById(`modal-goal-chk-${i}`);
        goals.push({
            id: i + 1,
            emoji: emojiEl ? emojiEl.textContent.trim() : '🎯',
            text: textEl && textEl.value.trim() ? textEl.value.trim() : `Goal ${i + 1}`,
            color: colorEl ? colorEl.value : '#10b981',
            checked: chkEl ? chkEl.checked : false
        });
    }
    saveUserGoalsList(goals);
    renderUserGoals();
    closeGoalsModal();
    if (typeof showToast === 'function') {
        showToast('5 Weekly Goals saved successfully! 🎯');
    }
}

function resetGoalsModalDefaults() {
    if (!confirm('Reset all 5 weekly goals to default targets?')) return;
    saveUserGoalsList(DEFAULT_USER_GOALS);
    renderUserGoals();
    openGoalsModal();
    if (typeof showToast === 'function') {
        showToast('Goals reset to defaults.');
    }
}

// Global modal close on Escape key
document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') {
        closeGoalsModal();
    }
});

// Date Filter & Dynamic Real Today Date Handlers
function jumpToMonthYear() {
    const monthSelect = document.getElementById("select-month");
    const yearSelect = document.getElementById("select-year");
    if (!monthSelect || !yearSelect) return;
    const m = monthSelect.value;
    const y = yearSelect.value;
    window.location.href = `/?year=${y}&month=${m}`;
}

function jumpToMonthlyDate() {
    const monthSelect = document.getElementById("month-sel");
    const yearSelect = document.getElementById("year-sel");
    const m = monthSelect ? monthSelect.value : 11;
    const y = yearSelect ? yearSelect.value : 2026;
    window.location.href = `/monthly?year=${y}&month=${m}`;
}

function updateRealTodayDate() {
    const el = document.getElementById("today-date-val");
    if (!el) return;
    try {
        const now = new Date();
        const options = { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' };
        el.textContent = now.toLocaleDateString('en-US', options);
    } catch (e) {}
}

// Auto initialize theme, goals & dynamic real today date
document.addEventListener('DOMContentLoaded', function() {
    initTheme();
    renderUserGoals();
    updateRealTodayDate();
    initNotificationBell();
});

// ========================================================
// FOCUS OS - SETTINGS MODAL & USER PREFERENCES
// ========================================================
async function openSettingsModal() {
    const modal = document.getElementById("settings-modal");
    if (!modal) return;
    modal.style.display = "flex";

    try {
        const res = await fetch("/api/settings");
        if (res.ok) {
            const data = await res.json();
            const s = data.settings;
            if (s) {
                const nameInput = document.getElementById("settings-display-name");
                if (nameInput) nameInput.value = s.display_name || "";
                const emailBox = document.getElementById("settings-user-email");
                if (emailBox) emailBox.textContent = s.email || "demo@habitcrm.com";
                const targetInput = document.getElementById("settings-daily-target");
                const targetRange = document.getElementById("settings-daily-target-range");
                const targetVal = document.getElementById("settings-daily-target-val");
                if (targetInput) targetInput.value = s.daily_hour_target || 8;
                if (targetRange) targetRange.value = s.daily_hour_target || 8;
                if (targetVal) targetVal.textContent = (s.daily_hour_target || 8) + " hrs";
                const themeSelect = document.getElementById("settings-theme-select");
                if (themeSelect) themeSelect.value = s.theme_preference || "dark";
                const remToggle = document.getElementById("settings-reminders-toggle");
                const remTime = document.getElementById("settings-reminder-time");
                if (remToggle) {
                    remToggle.checked = !!s.reminders_enabled;
                    remToggle.disabled = !s.email_verified;
                }
                if (remTime) remTime.value = s.reminder_time || "20:00";
                const sumToggle = document.getElementById("settings-summary-toggle");
                if (sumToggle) {
                    sumToggle.checked = !!s.weekly_summary_enabled;
                    sumToggle.disabled = !s.email_verified;
                }
                const remHint = document.getElementById("settings-reminder-hint");
                if (remHint) remHint.textContent = s.email_verified
                    ? "One email at your chosen time if habits are still open today."
                    : "Confirm your email address first (check your inbox) to enable reminders.";
                const tzInput = document.getElementById("settings-timezone");
                if (tzInput) {
                    tzInput.value = s.timezone || "UTC";
                    populateTimezoneList();
                }
                const notifToggle = document.getElementById("settings-notifications-toggle");
                if (notifToggle) notifToggle.checked = s.notifications_enabled !== false;
            }
        }
    } catch (err) {
        console.warn("Could not load settings:", err);
    }
}

function closeSettingsModal() {
    const modal = document.getElementById("settings-modal");
    if (modal) modal.style.display = "none";
}

async function saveUserSettings() {
    const saveBtn = document.getElementById("btn-save-settings");
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";
    }

    const payload = {
        display_name: document.getElementById("settings-display-name")?.value.trim() || "User",
        daily_hour_target: parseFloat(document.getElementById("settings-daily-target")?.value) || 8,
        theme_preference: document.getElementById("settings-theme-select")?.value || "dark",
        notifications_enabled: document.getElementById("settings-notifications-toggle")?.checked ?? true
    };
    const remToggleEl = document.getElementById("settings-reminders-toggle");
    if (remToggleEl && !remToggleEl.disabled) payload.reminders_enabled = remToggleEl.checked;
    const sumToggleEl = document.getElementById("settings-summary-toggle");
    if (sumToggleEl && !sumToggleEl.disabled) payload.weekly_summary_enabled = sumToggleEl.checked;
    const remTimeVal = document.getElementById("settings-reminder-time")?.value;
    if (remTimeVal) payload.reminder_time = remTimeVal;
    const tzValue = document.getElementById("settings-timezone")?.value.trim();
    const tzChanged = tzValue && tzValue !== window.USER_TZ;
    if (tzValue) payload.timezone = tzValue;

    try {
        const res = await fetch("/api/settings", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok && data.success) {
            showToast("Settings saved successfully!");
            // Update theme if changed
            if (payload.theme_preference) {
                setTheme(payload.theme_preference);
            }
            closeSettingsModal();
            if (tzChanged) {
                window.USER_TZ = tzValue;
                window.location.reload();  // dates/weeks are computed server-side in the user's timezone
            }
        } else {
            const detail = Array.isArray(data.detail) ? (data.detail[0]?.msg || "Invalid input") : data.detail;
            showToast("Error saving settings: " + (detail || "Please retry"));
        }
    } catch (err) {
        showToast("Network error saving settings");
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Save Settings";
        }
    }
}

async function exportUserData() {
    const btn = document.getElementById("btn-export-data");
    if (btn) btn.textContent = "Exporting...";

    try {
        const res = await fetch("/api/settings/export");
        if (!res.ok) throw new Error("Export failed");
        const data = await res.json();
        const jsonStr = JSON.stringify(data, null, 2);
        const blob = new Blob([jsonStr], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        const nowStr = new Date().toISOString().slice(0, 10);
        a.download = `focus_os_backup_${nowStr}.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        showToast("Backup exported successfully!");
    } catch (err) {
        showToast("Error exporting backup: " + err.message);
    } finally {
        if (btn) btn.textContent = "📥 Export Backup (JSON)";
    }
}

function resetDemoDataPrompt() {
    if (!confirm("Reset all habits, logs, and notes back to Focus OS defaults? This cannot be undone.")) return;
    resetDefaultHabits();
}

// ========================================================
// FOCUS OS - NOTIFICATION SYSTEM & BELL DROPDOWN
// ========================================================
async function initNotificationBell() {
    try {
        const res = await fetch("/api/notifications");
        if (res.ok) {
            const data = await res.json();
            const unreadCount = data.unread_count || 0;
            const bellDot = document.getElementById("bell-dot");
            const notifCount = document.getElementById("notif-count");
            if (bellDot) bellDot.style.display = unreadCount > 0 ? "block" : "none";
            if (notifCount) notifCount.textContent = data.total || 0;
        }
    } catch (e) {}
}

function toggleNotificationDropdown(event) {
    if (event) event.stopPropagation();
    closeProfileDropdown();
    const dropdown = document.getElementById("notification-dropdown");
    if (!dropdown) return;
    const isShowing = dropdown.style.display === "block";
    dropdown.style.display = isShowing ? "none" : "block";
    if (!isShowing) {
        loadNotifications();
    }
}

function closeNotificationDropdown() {
    const dropdown = document.getElementById("notification-dropdown");
    if (dropdown) dropdown.style.display = "none";
}

async function loadNotifications() {
    const listEl = document.getElementById("notification-list");
    if (!listEl) return;
    listEl.innerHTML = '<div style="padding: 0.85rem; text-align: center; font-size: 0.75rem; color: #94a3b8;">Loading notifications...</div>';

    try {
        const res = await fetch("/api/notifications");
        if (!res.ok) throw new Error("Failed to load notifications");
        const data = await res.json();
        const items = data.notifications || [];
        const notifCount = document.getElementById("notif-count");
        if (notifCount) notifCount.textContent = items.length;

        if (items.length === 0) {
            listEl.innerHTML = '<div style="padding: 1.25rem 0.85rem; text-align: center; font-size: 0.75rem; color: #94a3b8;">No notifications right now.<br>Your focus streak is up to date! 🎉</div>';
            return;
        }

        listEl.innerHTML = items.map(notificationItemHtml).join("");
    } catch (err) {
        listEl.innerHTML = `<div style="padding: 0.85rem; font-size: 0.75rem; color: #ef4444;">Error loading: ${escapeHtml(err.message)}</div>`;
    }
}

async function clearAllNotifications() {
    try {
        const res = await fetch("/api/notifications/clear", { method: "POST" });
        if (res.ok) {
            const listEl = document.getElementById("notification-list");
            if (listEl) {
                listEl.innerHTML = '<div style="padding: 1.25rem 0.85rem; text-align: center; font-size: 0.75rem; color: #94a3b8;">All notifications cleared! ✨</div>';
            }
            const bellDot = document.getElementById("bell-dot");
            if (bellDot) bellDot.style.display = "none";
            const notifCount = document.getElementById("notif-count");
            if (notifCount) notifCount.textContent = "0";
            showToast("Notifications cleared.");
        }
    } catch (e) {}
}

// ========================================================
// FOCUS OS - USER PROFILE DROPDOWN
// ========================================================
function toggleProfileDropdown(event) {
    if (event) event.stopPropagation();
    closeNotificationDropdown();
    const dropdown = document.getElementById("profile-dropdown");
    if (!dropdown) return;
    dropdown.style.display = dropdown.style.display === "block" ? "none" : "block";
}

function closeProfileDropdown() {
    const dropdown = document.getElementById("profile-dropdown");
    if (dropdown) dropdown.style.display = "none";
}

// Global click listener to close dropdowns
document.addEventListener("click", function(event) {
    if (!event.target.closest(".focus-dropdown-wrapper")) {
        closeNotificationDropdown();
        closeProfileDropdown();
        document.querySelectorAll(".domain-dropdown-menu").forEach(m => m.style.display = "none");
    }
});

// ---- Timezone helpers -------------------------------------------------------
function populateTimezoneList() {
    const list = document.getElementById("settings-timezone-list");
    if (!list || list.childElementCount) return;
    if (typeof Intl.supportedValuesOf !== "function") return;
    try {
        Intl.supportedValuesOf("timeZone").forEach(tz => {
            const opt = document.createElement("option");
            opt.value = tz;
            list.appendChild(opt);
        });
    } catch (e) { /* older browsers: free-text entry still works */ }
}

// Existing accounts default to UTC. Once per browser, adopt the browser's timezone so
// "today" and weekly boundaries match the user's real day (never for the shared demo account).
(async function autoDetectTimezone() {
    try {
        if (window.USER_IS_DEMO || !window.USER_TZ || window.USER_TZ !== "UTC") return;
        if (localStorage.getItem("tzAutoDetected")) return;
        const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
        localStorage.setItem("tzAutoDetected", "1");
        if (!detected || detected === "UTC") return;
        const res = await fetch("/api/settings", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ timezone: detected })
        });
        if (res.ok) window.location.reload();
    } catch (e) { /* non-fatal */ }
})();

// ---- Data portability & account deletion ------------------------------------
async function exportLogsCsv() {
    try {
        const res = await fetch("/api/settings/export?format=csv");
        if (!res.ok) throw new Error("Export failed");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `habit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        showToast("CSV exported successfully!");
    } catch (err) {
        showToast("Error exporting CSV: " + err.message);
    }
}

async function importUserData(input) {
    const file = input.files && input.files[0];
    input.value = "";
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { showToast("File is too large (limit 10 MB)."); return; }
    if (!confirm("Import this backup into your account? Existing logs are never overwritten; missing habits, logs and notes are added.")) return;
    try {
        const text = await file.text();
        const res = await fetch("/api/settings/import", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: text
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Import failed");
        const s = data.summary;
        showToast(`Imported ${s.habits_added} habits, ${s.logs_added} logs, ${s.notes_added} notes.`);
        setTimeout(() => window.location.reload(), 1500);
    } catch (err) {
        showToast("Import failed: " + err.message);
    }
}

function openDeleteAccountModal() {
    const modal = document.getElementById("delete-account-modal");
    if (!modal) return;
    document.getElementById("delete-account-password").value = "";
    document.getElementById("delete-account-confirm").value = "";
    document.getElementById("delete-account-error").textContent = "";
    modal.style.display = "flex";
}

function closeDeleteAccountModal() {
    const modal = document.getElementById("delete-account-modal");
    if (modal) modal.style.display = "none";
}

async function submitDeleteAccount() {
    const btn = document.getElementById("delete-account-submit");
    const err = document.getElementById("delete-account-error");
    err.textContent = "";
    btn.disabled = true;
    try {
        const res = await fetch("/api/account/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                password: document.getElementById("delete-account-password").value,
                confirm: document.getElementById("delete-account-confirm").value
            })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Could not delete account");
        window.location.href = "/login";
    } catch (e) {
        err.textContent = e.message;
        btn.disabled = false;
    }
}

// ---- Schedules & streak freezes -----------------------------------------------
function onScheduleTypeChange() {
    const t = document.getElementById("form-habit-schedule").value;
    document.getElementById("schedule-days-wrap").style.display = t === "weekdays" ? "block" : "none";
    document.getElementById("schedule-count-wrap").style.display = t === "weekly_count" ? "block" : "none";
}

function applyScheduleToForm(habit) {
    const type = habit.schedule_type || "daily";
    document.getElementById("form-habit-schedule").value = type;
    const days = habit.schedule_days || [];
    document.querySelectorAll(".sched-day").forEach(cb => { cb.checked = days.includes(parseInt(cb.value, 10)); });
    document.getElementById("form-habit-weekly-target").value = habit.weekly_target || 3;
    onScheduleTypeChange();
}

function readScheduleFromForm() {
    const type = document.getElementById("form-habit-schedule").value;
    const out = { schedule_type: type };
    if (type === "weekdays") {
        out.schedule_days = Array.from(document.querySelectorAll(".sched-day:checked")).map(cb => parseInt(cb.value, 10));
    } else if (type === "weekly_count") {
        out.weekly_target = parseInt(document.getElementById("form-habit-weekly-target").value, 10) || 3;
    }
    return out;
}

async function refreshFreezeInfo(habitId) {
    const info = document.getElementById("freeze-info");
    if (!info) return;
    info.textContent = "";
    try {
        const res = await fetch(`/api/habits/${habitId}/freezes`);
        if (!res.ok) return;
        const d = await res.json();
        info.textContent = `${d.remaining_this_month} of ${d.monthly_limit} freezes left this month`;
        const btn = document.getElementById("btn-freeze-today");
        if (btn) btn.disabled = d.remaining_this_month <= 0;
    } catch (e) { /* non-fatal */ }
}

async function freezeToday() {
    const id = document.getElementById("form-habit-id").value;
    if (!id) return;
    const d = new Date();
    const pad = n => String(n).padStart(2, "0");
    // "today" must be the user's calendar day; the server validates it against their timezone
    const todayLocal = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    try {
        const res = await fetch(`/api/habits/${id}/freeze`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ date: todayLocal })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Could not freeze today");
        showToast(data.already_frozen ? "Today is already frozen." : "Today frozen ❄️ Your streak is safe.");
        refreshFreezeInfo(id);
        setTimeout(() => window.location.reload(), 900);
    } catch (err) {
        showToast(err.message);
    }
}

// ---- Offline-aware check-ins (queue implemented in static/js/pwa.js) ------------
async function postCheckinWithOffline(payload) {
    if (window.HabitPWA && typeof window.HabitPWA.postCheckin === "function") {
        return window.HabitPWA.postCheckin(payload);
    }
    const res = await fetch("/api/habits/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    });
    return { queued: false, res: res, data: await res.json() };
}

// ---- Insights modal ------------------------------------------------------------
function closeInsightsModal() {
    const m = document.getElementById("insights-modal");
    if (m) m.style.display = "none";
}

function _el(tag, props, children) {
    const e = document.createElement(tag);
    Object.entries(props || {}).forEach(([k, v]) => {
        if (k === "text") e.textContent = v;
        else if (k === "style") e.style.cssText = v;
        else e.setAttribute(k, v);
    });
    (children || []).forEach(c => e.appendChild(c));
    return e;
}

function _statCard(label, value, sub, color) {
    return _el("div", { style: "flex:1;min-width:120px;background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.07);border-radius:10px;padding:0.6rem 0.75rem;" }, [
        _el("div", { text: label, style: "font-size:0.68rem;color:#94a3b8;text-transform:uppercase;letter-spacing:0.05em;" }),
        _el("div", { text: value, style: "font-size:1.35rem;font-weight:800;color:" + (color || "#fff") + ";" }),
        _el("div", { text: sub || "", style: "font-size:0.7rem;color:#94a3b8;min-height:1em;" })
    ]);
}

function renderInsights(d) {
    const body = document.getElementById("insights-body");
    body.textContent = "";
    const tw = d.this_week, lw = d.last_week;
    const delta = d.delta_pct;
    const deltaTxt = delta === null || delta === undefined ? "vs last week: n/a" : (delta >= 0 ? "+" : "") + delta + " pts vs last week";
    const deltaColor = delta === null || delta === undefined ? "#94a3b8" : (delta >= 0 ? "#10b981" : "#f87171");

    body.appendChild(_el("div", { style: "display:flex;gap:0.6rem;flex-wrap:wrap;margin-bottom:0.9rem;" }, [
        _statCard("This week", tw.rate_pct + "%", deltaTxt, deltaColor),
        _statCard("Last week", lw.rate_pct + "%", lw.completed + " of " + lw.eligible + " check-ins"),
        _statCard("Last 30 days", String(d.last_30_days.completions), d.last_30_days.active_days + " active days"),
        _statCard("Focus hours", String(d.last_30_days.hours), "last 30 days")
    ]));

    // 4-week trend bars
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 240 70");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Weekly completion trend");
    svg.style.cssText = "width:100%;max-width:360px;height:auto;";
    d.weekly_trend.forEach((w, i) => {
        const h = Math.max(2, Math.round(w.rate_pct * 0.5));
        const rect = document.createElementNS(svgNS, "rect");
        rect.setAttribute("x", 12 + i * 58); rect.setAttribute("y", 52 - h);
        rect.setAttribute("width", 40); rect.setAttribute("height", h); rect.setAttribute("rx", 4);
        rect.setAttribute("fill", i === d.weekly_trend.length - 1 ? "#10b981" : "#38bdf8");
        svg.appendChild(rect);
        const t = document.createElementNS(svgNS, "text");
        t.setAttribute("x", 32 + i * 58); t.setAttribute("y", 64); t.setAttribute("text-anchor", "middle");
        t.setAttribute("font-size", 9); t.setAttribute("fill", "#94a3b8");
        t.textContent = w.rate_pct + "%";
        svg.appendChild(t);
    });
    body.appendChild(_el("div", { style: "margin-bottom:0.9rem;" }, [
        _el("div", { text: "Weekly completion (last 4 weeks)", style: "font-size:0.75rem;color:#94a3b8;margin-bottom:0.3rem;" }), svg
    ]));

    const list = _el("ul", { style: "padding-left:1.1rem;margin:0 0 0.5rem;font-size:0.88rem;line-height:1.55;" });
    (d.highlights || []).forEach(t => list.appendChild(_el("li", { text: t })));
    body.appendChild(_el("div", { text: "Highlights", style: "font-size:0.78rem;font-weight:700;color:#10b981;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:0.3rem;" }));
    body.appendChild(list);

    if (!d.has_data) {
        body.appendChild(_el("p", { text: "Tip: complete a few habits and come back - insights get sharper after about two weeks of data.", style: "font-size:0.78rem;color:#94a3b8;" }));
    }
}

async function openInsightsModal() {
    const m = document.getElementById("insights-modal");
    if (!m) return;
    m.style.display = "flex";
    const body = document.getElementById("insights-body");
    body.textContent = "Loading your insights…";
    try {
        const res = await fetch("/api/insights");
        if (!res.ok) throw new Error("Could not load insights");
        renderInsights(await res.json());
    } catch (e) {
        body.textContent = e.message;
    }
}
