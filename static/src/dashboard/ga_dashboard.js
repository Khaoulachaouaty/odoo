/** @odoo-module **/
// Tableau de bord anti-gaspillage : cartes KPI + graphiques Chart.js (lecture seule).
import { Component, onWillStart, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";

const COULEURS = ["#5B3E96", "#E3A245", "#2F7A5B", "#2E86AB", "#C0504D", "#8E6CC4", "#F2C14E", "#5FA8D3"];

export class AntiGaspillageDashboard extends Component {
    static template = "anti_gaspillage.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null });
        this.refs = {
            ventes: useRef("ventes"), categories: useRef("categories"), top: useRef("top"),
            peremption: useRef("peremption"), bilan: useRef("bilan"), prevision: useRef("prevision"),
        };
        this.charts = [];
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this.charger();
        });
        onMounted(() => this.dessiner());
        onWillUnmount(() => this.detruire());
    }

    async charger() {
        this.state.data = await this.orm.call("anti.gaspillage.dashboard", "get_data", []);
    }

    async actualiser() {
        await this.charger();
        this.detruire();
        this.dessiner();
    }

    detruire() {
        this.charts.forEach((c) => c.destroy());
        this.charts = [];
    }

    graphique(ref, config) {
        if (ref.el) {
            config.options = Object.assign({ responsive: true, maintainAspectRatio: false,
                plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } } }, config.options || {});
            this.charts.push(new Chart(ref.el, config));
        }
    }

    dessiner() {
        const d = this.state.data;
        if (!d) return;
        const axes = { y: { beginAtZero: true, grid: { color: "#EEE9F6" } }, x: { grid: { display: false } } };
        this.graphique(this.refs.ventes, {
            type: "line",
            data: { labels: d.ventes_jour.labels, datasets: [{ label: "Chiffre d'affaires (" + d.kpi.devise + ")",
                data: d.ventes_jour.values, borderColor: "#5B3E96", backgroundColor: "rgba(91,62,150,0.15)",
                fill: true, tension: 0.35, pointRadius: 2 }] },
            options: { scales: axes, plugins: { legend: { display: false } } },
        });
        this.graphique(this.refs.categories, {
            type: "doughnut",
            data: { labels: d.categories.labels, datasets: [{ data: d.categories.values,
                backgroundColor: ["#5B3E96", "#E3A245", "#2F7A5B", "#2E86AB"], borderWidth: 2 }] },
            options: { cutout: "62%", plugins: { legend: { position: "bottom" } } },
        });
        this.graphique(this.refs.top, {
            type: "bar",
            data: { labels: d.top.labels, datasets: [{ label: "Chiffre d'affaires (" + d.kpi.devise + ")",
                data: d.top.ca, backgroundColor: "#E3A245", borderRadius: 6 }] },
            options: { indexAxis: "y", scales: { x: { beginAtZero: true, grid: { color: "#EEE9F6" } }, y: { grid: { display: false } } },
                plugins: { legend: { display: false } } },
        });
        this.graphique(this.refs.peremption, {
            type: "bar",
            data: { labels: d.peremption.labels, datasets: d.peremption.datasets.map((ds, i) =>
                Object.assign(ds, { backgroundColor: COULEURS[i % COULEURS.length], borderRadius: 4 })) },
            options: { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, grid: { color: "#EEE9F6" } } },
                plugins: { legend: { position: "bottom" } } },
        });
        this.graphique(this.refs.bilan, {
            type: "doughnut",
            data: { labels: d.bilan.labels, datasets: [{ data: d.bilan.values,
                backgroundColor: ["#2E86AB", "#2F7A5B", "#C0504D"], borderWidth: 2 }] },
            options: { cutout: "62%", plugins: { legend: { position: "bottom" } } },
        });
        this.graphique(this.refs.prevision, {
            type: "bar",
            data: { labels: d.prevision.labels, datasets: [
                { label: "Quantité cible (Big Data)", data: d.prevision.cible, backgroundColor: "#5B3E96", borderRadius: 4 },
                { label: "Stock Odoo non périmé", data: d.prevision.stock, backgroundColor: "#E3A245", borderRadius: 4 }] },
            options: { scales: axes, plugins: { legend: { position: "bottom" } } },
        });
    }

    format(n, dec = 0) {
        return (n || 0).toLocaleString("fr-FR", { minimumFractionDigits: dec, maximumFractionDigits: dec });
    }

    classeJours(j) {
        return j <= 0 ? "ga_rouge" : j === 1 ? "ga_orange" : "ga_vert";
    }

    ouvrir(xmlid) {
        this.action.doAction(xmlid);
    }
}

registry.category("actions").add("anti_gaspillage.dashboard", AntiGaspillageDashboard);
