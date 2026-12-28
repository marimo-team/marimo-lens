# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "marimo[recommended]>=0.26.1",
#     "marimo-lens",
#     "altair",
# ]
# ///

import marimo

__generated_with = "0.26.1"
app = marimo.App()


@app.cell
def _():
    import altair as alt
    import marimo as mo

    return alt, mo


@app.cell
def _(mo):
    revenue = [
        {"month": "January", "revenue": 42},
        {"month": "February", "revenue": 58},
        {"month": "March", "revenue": 39},
    ]
    mo.ui.table(revenue, selection=None)
    return (revenue,)


@app.cell
def _(alt, mo, revenue):
    chart = (
        alt.Chart(alt.Data(values=revenue))
        .mark_bar(color="#1D7363")
        .encode(
            x=alt.X("month:N", sort=None, title="Month"),
            y=alt.Y("revenue:Q", title="Revenue (USD thousands)"),
            tooltip=["month:N", "revenue:Q"],
        )
        .properties(title="Monthly revenue", width="container", height=220)
    )
    mo.ui.altair_chart(chart)


@app.cell
def _(mo, revenue):
    peak = max(revenue, key=lambda row: row["revenue"])
    mo.md(
        f"**{peak['month']} leads with {peak['revenue']} thousand dollars.** "
        "These figures show revenue totals."
    )


if __name__ == "__main__":
    app.run()
