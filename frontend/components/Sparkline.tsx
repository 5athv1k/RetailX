'use client';

import { useId } from 'react';

interface SparklineProps {
  values: number[];
  width?: number;
  height?: number;
  color?: string;
}

export default function Sparkline({ values, width = 110, height = 32, color = 'var(--accent-indigo)' }: SparklineProps) {
  const gradientId = useId();
  // Always render exactly 14 slots; zero-fill at the start for missing days
  const SLOTS = 14;
  const padded: number[] = Array(Math.max(0, SLOTS - (values?.length ?? 0))).fill(0).concat(values ?? []);
  const trimmed = padded.slice(-SLOTS);

  if (trimmed.every((v) => v === 0)) {
    // All zeros → flat baseline line
    return (
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-label="14-day velocity sparkline">
        <line x1="0" y1={height / 2} x2={width} y2={height / 2} stroke="var(--chart-grid)" strokeWidth="1.5" />
      </svg>
    );
  }

  const min = Math.min(...trimmed);
  const max = Math.max(...trimmed);
  const range = max - min || 1;
  const pad = 3;

  const pts = trimmed.map((v, i) => {
    const x = (i / (SLOTS - 1)) * width;
    const y = height - pad - ((v - min) / range) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const polyPoints = pts.join(' ');
  // Closed path for the gradient fill area
  const fillPath = `M${pts[0]} L${pts.join(' L')} L${width},${height} L0,${height} Z`;

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-label="14-day velocity sparkline">
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.3" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={fillPath} fill={`url(#${gradientId})`} />
      <polyline fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" points={polyPoints} />
    </svg>
  );
}
