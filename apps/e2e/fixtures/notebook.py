# /// script
# [tool.marimo-lens]
# autoload = false
# ///

import marimo

__generated_with = "0.24.0"
app = marimo.App(width="medium")


@app.cell(hide_code=True)
def _():
    import marimo as mo
    import marimo_lens

    return marimo_lens, mo


@app.cell
def _():
    reporting_months = ["January", "February", "March"]
    return (reporting_months,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    # Regional revenue

    Method notes: [Read the methodology](#methodology).

    ### Methodology

    Monthly totals are fixed fixture values for interaction tests.
    """)


@app.cell(hide_code=True)
def _(mo):
    show_revenue = mo.ui.checkbox(value=True, label="Show revenue")
    mo.hstack([show_revenue], justify="start")
    return (show_revenue,)


@app.cell(hide_code=True)
def _(mo, workload):
    mo.Html(
        '<section aria-label="Streaming table" style="max-height:120px;overflow:auto">'
        '<span id="stream-tick">0</span><table>'
        + "".join(
            "<tr>"
            + "".join(f"<td>{_row * 8 + _col}</td>" for _col in range(8))
            + "</tr>"
            for _row in range(int(workload.value))
        )
        + "</table></section>"
    )


@app.cell(hide_code=True)
def _(mo, show_revenue):
    mo.stop(not show_revenue.value)
    mo.Html(
        """
        <section id="revenue-chart" aria-label="Revenue by month"
          style="display:grid;gap:16px;padding:20px;border:1px solid currentColor">
          <strong>Revenue by month</strong>
          <div style="display:flex;gap:12px;align-items:center">
            <span>January</span>
            <span style="width:30%;height:24px;background:#0880ea"></span>
            <span>42</span>
          </div>
          <div style="display:flex;gap:12px;align-items:center">
            <span>February</span>
            <span style="width:45%;height:24px;background:#0880ea"></span>
            <span>58</span>
          </div>
          <div style="display:flex;gap:12px;align-items:center">
            <span>March</span>
            <span style="width:55%;height:24px;background:#0880ea"></span>
            <span>67</span>
          </div>
        </section>
        """
    )


@app.cell(hide_code=True)
def _(marimo_lens):
    lens = marimo_lens.mount()
    held = {}
    return held, lens


@app.cell(hide_code=True)
def _(mo):
    views = mo.ui.dropdown(
        ["Single", "Duplicate", "Hidden"], value="Single", label="Lens views"
    )
    workload = mo.ui.dropdown(["0", "1000"], value="0", label="Table rows")
    mo.hstack([views, workload], justify="start", wrap=True)
    return views, workload


@app.cell(hide_code=True)
def _(lens, mo, views):
    mo.stop(views.value == "Hidden")
    mo.output.replace(mo.vstack([lens, lens]) if views.value == "Duplicate" else lens)


@app.cell(hide_code=True)
def _(mo):
    # A chart keeps its own size while the output around it widens.
    mo.Html(
        """
        <figure aria-label="Fixed-size chart" style="margin:0">
          <svg width="320" height="160" viewBox="0 0 320 160">
            <rect x="20" y="40" width="60" height="120" fill="#0880ea"></rect>
            <rect x="130" y="80" width="60" height="80" fill="#0880ea"></rect>
            <rect x="240" y="20" width="60" height="140" fill="#0880ea"></rect>
          </svg>
        </figure>
        """
    )


if __name__ == "__main__":
    app.run()
