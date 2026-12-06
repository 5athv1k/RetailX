/**
 * Business Decision Engine & Plain-Language Translators
 *
 * Translates complex ML outputs, panel regressions, and forecasts
 * into actionable business decisions for retail shop owners.
 */

export interface ProductDecisionSummary {
  currentPrice: number;
  recommendedPrice: number;
  priceDelta: number;
  priceChangePct: number;
  action: 'increase' | 'decrease' | 'maintain';
  actionText: string;
  forecastedDemandDaily: number;
  forecastedDemandWeekly: number;
  forecastedDemandDisplay: string;
  expectedRevenueDaily: number;
  expectedRevenueWeekly: number;
  expectedRevenueDisplay: string;
  expectedMarginDaily: number;
  expectedMarginWeekly: number;
  expectedMarginDisplay: string;
  weeklyRevenueDelta: number;
  weeklyMarginDelta: number;
  currentInventory: number;
  inventoryCoverageDays: number | null;
  inventoryStatus: 'low' | 'excess' | 'dormant' | 'healthy' | 'out_of_stock';
  inventoryStatusLabel: string;
  demandTrend: 'increasing' | 'decreasing' | 'stable';
  demandTrendLabel: string;
  businessReason: string;
  shopOwnerTakeaway: string;
  isActionGated: boolean;
}

export function computeInventoryCoverage(inventory: number, dailyVelocity: number): {
  days: number | null;
  status: 'low' | 'excess' | 'dormant' | 'healthy' | 'out_of_stock';
  label: string;
} {
  const inv = Math.max(0, Number(inventory || 0));
  const vel = Number(dailyVelocity || 0);

  if (inv === 0) {
    return { days: 0, status: 'out_of_stock', label: 'Out of Stock' };
  }
  if (vel <= 0.05) {
    return { days: null, status: 'dormant', label: 'Dormant Stock (0 sales/14d)' };
  }

  const rawDays = inv / vel;
  const days = Math.round(rawDays);

  if (days < 7) {
    return { days, status: 'low', label: `Low Stock · ${days}d buffer` };
  } else if (days > 90) {
    return { days: 90, status: 'excess', label: 'Excess Stock · >90d buffer' };
  } else if (days > 45) {
    return { days, status: 'excess', label: `High Stock · ${days}d buffer` };
  } else {
    return { days, status: 'healthy', label: `Healthy Stock · ${days}d buffer` };
  }
}

export function computeDemandTrend(sparkline: number[] = [], forecastP50Series: number[] = []): {
  trend: 'increasing' | 'decreasing' | 'stable';
  label: string;
} {
  // If we have forecast series
  if (forecastP50Series && forecastP50Series.length >= 7) {
    const firstHalf = forecastP50Series.slice(0, Math.floor(forecastP50Series.length / 2));
    const secondHalf = forecastP50Series.slice(Math.floor(forecastP50Series.length / 2));
    const avg1 = firstHalf.reduce((a, b) => a + b, 0) / firstHalf.length;
    const avg2 = secondHalf.reduce((a, b) => a + b, 0) / secondHalf.length;

    const diffPct = avg1 > 0 ? ((avg2 - avg1) / avg1) * 100 : 0;
    if (diffPct > 5) return { trend: 'increasing', label: `↗ Growing (+${Math.round(diffPct)}% over horizon)` };
    if (diffPct < -5) return { trend: 'decreasing', label: `↘ Softening (${Math.round(diffPct)}% over horizon)` };
    return { trend: 'stable', label: '→ Steady customer demand' };
  }

  // Fallback to recent sparkline actuals
  if (sparkline && sparkline.length >= 6) {
    const half = Math.floor(sparkline.length / 2);
    const recent = sparkline.slice(half);
    const older = sparkline.slice(0, half);
    const avgRecent = recent.reduce((a, b) => a + b, 0) / recent.length;
    const avgOlder = older.reduce((a, b) => a + b, 0) / older.length;

    if (avgOlder > 0) {
      const diff = ((avgRecent - avgOlder) / avgOlder) * 100;
      if (diff > 10) return { trend: 'increasing', label: '↗ Trending upward' };
      if (diff < -10) return { trend: 'decreasing', label: '↘ Trending downward' };
    }
  }

  return { trend: 'stable', label: '→ Steady pace' };
}

export function formatDemandUnits(units: number): string {
  const u = Number(units || 0);
  if (u <= 0.01) return '0 units';
  if (u < 5) return `${u.toFixed(1)} units`;
  return `${Math.round(u).toLocaleString()} units`;
}

export function buildProductDecisionSummary(
  product: any,
  forecast: any,
  opt: any,
  elasticity: number | null = null,
  currencyFmt: (val: number, opts?: any) => string = (v) => `$${Number(v).toFixed(2)}`
): ProductDecisionSummary {
  const currentP = Number(product?.current_price || product?.list_price || 0);
  const cost = Number(product?.base_cost || 0);
  const inventory = Number(product?.inventory || 0);

  const recP = Number(opt?.recommended_price || currentP);
  const priceDelta = recP - currentP;
  const priceChangePct = currentP > 0 ? (priceDelta / currentP) * 100 : 0;

  const rawReason = String(opt?.reason || '').toLowerCase();
  const isActionGated = rawReason.includes('action gate') ||
                        rawReason.includes('non-conforming') ||
                        rawReason.includes('uncertainty') ||
                        rawReason.includes('noise');

  // Action Classification
  let action: 'increase' | 'decrease' | 'maintain' = 'maintain';
  if (!isActionGated) {
    if (priceDelta > 0.01) action = 'increase';
    else if (priceDelta < -0.01) action = 'decrease';
  }

  // Daily expected demand & financials
  const p50Forecast = forecast?.forecast?.length > 0
    ? Number(forecast.forecast[0].p50 || 0)
    : Number(opt?.expected_demand || 10);

  const expectedDemandDaily = Number(opt?.expected_demand != null ? opt.expected_demand : p50Forecast);
  const expectedDemandWeekly = expectedDemandDaily * 7;

  const expectedRevenueDaily = Number(opt?.expected_revenue != null ? opt.expected_revenue : (recP * expectedDemandDaily));
  const expectedRevenueWeekly = expectedRevenueDaily * 7;

  const expectedMarginDaily = Number(opt?.expected_margin != null ? opt.expected_margin : ((recP - cost) * expectedDemandDaily));
  const expectedMarginWeekly = expectedMarginDaily * 7;

  // Baseline counterfactuals (at current price)
  const baseDemandDaily = p50Forecast;
  const baseDemandWeekly = baseDemandDaily * 7;
  const baseRevenueWeekly = currentP * baseDemandWeekly;
  const baseMarginWeekly = (currentP - cost) * baseDemandWeekly;

  const weeklyRevenueDelta = isActionGated ? 0 : Math.round(expectedRevenueWeekly - baseRevenueWeekly);
  const weeklyMarginDelta = isActionGated ? 0 : Math.round(expectedMarginWeekly - baseMarginWeekly);

  // Velocity & Inventory
  const sparkline: number[] = product?.sparkline || [];
  const p50Series: number[] = (forecast?.forecast || []).map((f: any) => Number(f.p50 || 0));
  const avgSales = sparkline.length > 0
    ? sparkline.reduce((a, b) => a + b, 0) / sparkline.length
    : (expectedDemandDaily || 1);

  const invCoverage = computeInventoryCoverage(inventory, avgSales);
  const trendInfo = computeDemandTrend(sparkline, p50Series);

  // Action directive text
  let actionText = `Maintain the current price at ${currencyFmt(currentP)}`;
  if (action === 'increase') {
    actionText = `Consider increasing the price to ${currencyFmt(recP)} (+${priceChangePct.toFixed(1)}%)`;
  } else if (action === 'decrease') {
    actionText = `Consider reducing the price to ${currencyFmt(recP)} (${priceChangePct.toFixed(1)}%)`;
  }

  // Business reasoning & Shop owner takeaway
  let businessReason = '';
  let shopOwnerTakeaway = '';

  const beta = Number(elasticity != null ? elasticity : (opt?.elasticity ?? -1.0));
  const absBeta = Math.abs(beta);

  if (isActionGated) {
    businessReason = `Customer demand elasticity is statistically uncertain or volatile (β = ${beta.toFixed(2)}). The system enforces an Action Gate to prevent risky price swings that could hurt sales volume.`;
    shopOwnerTakeaway = `Maintain shelf price at ${currencyFmt(currentP)}. Keep pricing stable until more consistent transaction history is established.`;
  } else if (invCoverage.status === 'low') {
    businessReason = `Available inventory (${Math.round(inventory)} units) is running low with under 7 days of stock.`;
    if (action === 'increase') {
      shopOwnerTakeaway = `Raise price to ${currencyFmt(recP)} to slow depletion rate while capturing higher margin before restock arrives.`;
    } else {
      shopOwnerTakeaway = `Maintain price to protect customer availability while replenishing stock.`;
    }
  } else if (invCoverage.status === 'excess' || invCoverage.status === 'dormant') {
    businessReason = `Stock is elevated (${Math.round(inventory)} units on hand, ${invCoverage.label}). Holding excess inventory ties up working capital.`;
    if (action === 'decrease') {
      shopOwnerTakeaway = `Reduce price to ${currencyFmt(recP)} to stimulate customer demand and accelerate sell-through without dropping below wholesale cost (${currencyFmt(cost)}).`;
    } else {
      shopOwnerTakeaway = `Promote this product or monitor velocity to prevent inventory stagnation.`;
    }
  } else if (action === 'increase') {
    businessReason = `Customer demand for this product is price-inelastic (|β| = ${absBeta.toFixed(2)} < 1.0). Shoppers purchase this essential item consistently regardless of modest price adjustments.`;
    shopOwnerTakeaway = `Raise price by ${currencyFmt(priceDelta)} to earn an estimated +${currencyFmt(Math.max(0, weeklyMarginDelta))} extra profit per week with virtually no loss in customer volume.`;
  } else if (action === 'decrease') {
    businessReason = `Shoppers are price-sensitive for this product (|β| = ${absBeta.toFixed(2)} > 1.0). A targeted promotional discount captures higher unit sales.`;
    shopOwnerTakeaway = `Discount price by ${currencyFmt(Math.abs(priceDelta))} to unlock volume expansion and generate higher total revenue.`;
  } else {
    businessReason = `Current selling price (${currencyFmt(currentP)}) is situated directly at the profit-maximizing equilibrium.`;
    shopOwnerTakeaway = `Maintain current pricing. It currently maximizes earnings under existing customer demand.`;
  }

  return {
    currentPrice: currentP,
    recommendedPrice: recP,
    priceDelta,
    priceChangePct,
    action,
    actionText,
    forecastedDemandDaily: expectedDemandDaily,
    forecastedDemandWeekly: expectedDemandWeekly,
    forecastedDemandDisplay: `${formatDemandUnits(expectedDemandDaily)}/day (~${formatDemandUnits(expectedDemandWeekly)}/wk)`,
    expectedRevenueDaily,
    expectedRevenueWeekly,
    expectedRevenueDisplay: `${currencyFmt(expectedRevenueDaily)}/day (~${currencyFmt(expectedRevenueWeekly, { decimals: 0 })}/wk)`,
    expectedMarginDaily,
    expectedMarginWeekly,
    expectedMarginDisplay: `${currencyFmt(expectedMarginDaily)}/day (~${currencyFmt(expectedMarginWeekly, { decimals: 0 })}/wk)`,
    weeklyRevenueDelta,
    weeklyMarginDelta,
    currentInventory: inventory,
    inventoryCoverageDays: invCoverage.days,
    inventoryStatus: invCoverage.status,
    inventoryStatusLabel: invCoverage.label,
    demandTrend: trendInfo.trend,
    demandTrendLabel: trendInfo.label,
    businessReason,
    shopOwnerTakeaway,
    isActionGated,
  };
}
