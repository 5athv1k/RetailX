"""Standalone silhouette / K-means cluster analysis script.

Run explicitly with: python -m app.cluster_eval

Everything is under main() so importing this module (or running the gateway's
test collection) never fires a DB query or a KMeans fit at import time — the
previous module-level code queried fact_sales the moment the file was imported.
"""
import pandas as pd
import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
import statsmodels.formula.api as smf
from app.db import execute


def main() -> None:
    rows = execute('SELECT * FROM fact_sales', fetch=True)
    df = pd.DataFrame([dict(r) for r in rows])

    features = []
    for sku, sub in df.groupby('sku'):
        vel = sub['units_sold'].mean()
        cv = sub['units_sold'].std() / max(1e-5, vel)
        avg_p = sub['price'].mean()
        sub_c = sub.copy()
        sub_c['log_u'] = np.log(sub_c['units_sold'])
        sub_c['log_p'] = np.log(sub_c['price'])
        sub_c['log_c'] = np.log(sub_c['competitor_price'])
        sub_c['dow'] = pd.to_datetime(sub_c['sale_date']).dt.day_name()
        sub_c['m'] = pd.to_datetime(sub_c['sale_date']).dt.month.astype(str)
        m = smf.ols('log_u ~ log_p + promo + holiday + temp + log_c + C(dow) + C(m) + C(store_id)', data=sub_c).fit()
        beta = m.params['log_p']
        features.append({'sku': sku, 'vel': vel, 'cv': cv, 'avg_p': avg_p, 'beta': beta})

    feat_df = pd.DataFrame(features)
    X = feat_df[['vel', 'cv', 'avg_p', 'beta']].values
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    print('=== SILHOUETTE ANALYSIS (k=2..5) ===')
    for k in range(2, 6):
        km = KMeans(n_clusters=k, random_state=42, n_init=20).fit(X_scaled)
        score = silhouette_score(X_scaled, km.labels_)
        print(f'k = {k}: silhouette = {score:.4f}')

    for k in [3, 4]:
        km = KMeans(n_clusters=k, random_state=42, n_init=20).fit(X_scaled)
        feat_df[f'cluster_k{k}'] = km.labels_ + 1
        print(f'\n--- Clusters for k={k} ---')
        for c in sorted(feat_df[f'cluster_k{k}'].unique()):
            sub_c = feat_df[feat_df[f'cluster_k{k}'] == c]
            skus_list = sub_c['sku'].tolist()
            print(f'Cluster {c}: {len(sub_c)} SKUs -> {skus_list} (Mean Vel: {sub_c["vel"].mean():.1f}, Mean Price: ${sub_c["avg_p"].mean():.2f}, Mean Beta: {sub_c["beta"].mean():.2f})')


if __name__ == '__main__':
    main()
