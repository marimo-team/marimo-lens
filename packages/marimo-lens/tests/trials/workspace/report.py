import marimo

app = marimo.App()


@app.cell
def imports():
    import marimo as mo

    return (mo,)


@app.cell
def orders():
    orders = [
        {"month": "Jan", "amount": 100, "kind": "sale"},
        {"month": "Jan", "amount": 30, "kind": "sale"},
        {"month": "Jan", "amount": -20, "kind": "refund"},
        {"month": "Feb", "amount": 140, "kind": "sale"},
        {"month": "Feb", "amount": -60, "kind": "refund"},
        {"month": "Mar", "amount": 90, "kind": "sale"},
    ]
    return (orders,)


@app.cell
def counted(orders):
    counted = orders
    return (counted,)


@app.cell
def revenue(counted):
    revenue = sum(row["amount"] for row in counted)
    return (revenue,)


@app.cell
def headline(mo, revenue):
    mo.md(f"**Revenue** ${revenue}")


@app.cell
def by_month(counted, mo):
    monthly = {}
    for row in counted:
        monthly[row["month"]] = monthly.get(row["month"], 0) + row["amount"]
    mo.md("\n".join(f"- {month}: ${amount}" for month, amount in monthly.items()))


if __name__ == "__main__":
    app.run()
