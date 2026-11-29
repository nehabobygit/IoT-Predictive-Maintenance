/* Live page fragments preserve the server-rendered dashboard and chart settings. */
(() => {
    if (!window.EventSource) return;
    const stream = new EventSource("/api/events");
    let pending = false;
    let active = false;
    let edited = false;
    let timer = null;

    document.addEventListener("input", event => {
        const form = event.target.closest('.main form[method="POST"]');
        if (form && event.target.type !== "hidden") edited = true;
    });
    document.addEventListener("reset", () => {
        edited = false;
        schedule();
    });
    document.addEventListener("focusout", schedule);

    function schedule() {
        if (!pending || active || timer || edited) return;
        timer = window.setTimeout(update, 900);
    }

    async function update() {
        timer = null;
        const main = document.querySelector("main.main");
        if (!main || main.contains(document.activeElement) || edited) return;
        active = true;
        pending = false;
        try {
            const result = await fetch(window.location.href, { cache: "no-store" });
            if (!result.ok || result.redirected) return;
            const doc = new DOMParser().parseFromString(await result.text(), "text/html");
            const replacement = doc.querySelector("main.main");
            if (!replacement || edited || main.contains(document.activeElement)) {
                pending = true;
                return;
            }
            const incoming = document.importNode(replacement, true);
            const plots = [...main.querySelectorAll(".js-plotly-plot")];
            for (const plot of plots) {
                const target = incoming.querySelector("#" + CSS.escape(plot.id));
                if (target) target.replaceWith(plot);
                else window.Plotly.purge(plot);
            }
            main.replaceWith(incoming);
            if (window.renderSensorCharts) window.renderSensorCharts();
            document.dispatchEvent(new Event("iot:dashboard-updated"));
        } catch (error) {
            console.debug("Live update will retry", error.name);
            pending = true;
        } finally {
            active = false;
            schedule();
        }
    }

    stream.addEventListener("changed", () => {
        pending = true;
        schedule();
    });
    window.addEventListener("pagehide", () => stream.close());
})();

