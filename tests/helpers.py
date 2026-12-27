def make_passing_prices() -> list[float]:
    prices = [100.0]
    price_changes = (2.0, 2.0, 2.0, 2.0, 2.0, -2.0, -2.0, -2.0)

    for index in range(999):
        prices.append(prices[-1] + price_changes[index % len(price_changes)])

    for _ in range(3):
        prices.append(prices[-1] - 1.0)

    for _ in range(400):
        prices.append(prices[-1] + 10.0)

    return prices
