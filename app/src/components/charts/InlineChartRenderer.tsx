import React, { useEffect, useRef } from "react";
import {
  CHART_UNIT_LABELS,
  describeChartSelectionGaps,
  dropEmptyDatasets,
  parseChartConfigFromElement,
  splitDatasetsByUnit,
  tableToChartSelection,
  parseTableFromElement,
} from "@/utils/data-parser";
import TimeSeriesChart from "./TimeSeriesChart";
import ComparisonChart from "./ComparisonChart";
// @ts-ignore
import { createRoot } from "react-dom/client";

// No props needed, it scans the DOM
export default function InlineChartRenderer() {
  const processedTables = useRef<Set<HTMLTableElement>>(new Set());

  useEffect(() => {
    // Find all tables in the article content
    const article = document.getElementById("article-content");
    if (!article) return;

    // Everything this effect creates imperatively is tracked here so teardown
    // (unmount, or StrictMode's mount/unmount/mount double-invoke) leaves no
    // React root, animation frame, ResizeObserver or chart container behind.
    const roots: ReturnType<typeof createRoot>[] = [];
    const frames: number[] = [];
    const createdNodes: Element[] = [];
    let tornDown = false;

    const mountChart = (mount: HTMLElement, element: React.ReactElement) => {
      const root = createRoot(mount);
      roots.push(root);
      // Deferred one frame so ResponsiveContainer can measure the container.
      frames.push(
        requestAnimationFrame(() => {
          // A teardown can land between scheduling and this callback (StrictMode
          // double-invoke, navigation): never render into a detached mount.
          if (tornDown) return;
          root.render(element);
        }),
      );
    };

    const tables = article.querySelectorAll("table");

    tables.forEach((table) => {
      // Cast to HTMLTableElement
      const tableElement = table as HTMLTableElement;

      if (processedTables.current.has(tableElement)) return;

      // Prevent processing if it's already part of a chart we created (nested check)
      if (tableElement.closest(".chart-container")) return;

      const chartConfig = parseChartConfigFromElement(tableElement);
      if (!chartConfig) return;

      // The chart is a *sibling of the table's scroll region*, not a child of
      // it: inside the 600px-capped region the chart would be hidden behind the
      // very scroll box the cap creates. The opt-in marker lookup above is
      // unaffected — it reads `previousElementSibling` on the table.
      const anchor = tableElement.closest(".table-scroll") ?? tableElement;

      const tableData = parseTableFromElement(tableElement);
      if (!tableData) return;

      const resolved = tableToChartSelection(tableData, chartConfig.columns);
      const gaps = describeChartSelectionGaps(resolved);

      // An explicitly requested chart is withheld as soon as one requested
      // column is missing, ambiguous or holds no numeric value (F09): drawing
      // the remaining columns would still show the marker's title and claim a
      // comparison the chart is not making. The table stays the source of
      // record.
      if (
        resolved.data === null ||
        (chartConfig.columns !== undefined && !resolved.complete)
      ) {
        const noteContainer = document.createElement("div");
        noteContainer.className =
          "my-8 rounded-lg border border-border bg-card p-4";
        noteContainer.dataset.chartWithheld = "true";
        noteContainer.appendChild(
          createChartNote(
            gaps.length > 0
              ? `No chart is drawn for this table: ${gaps.join("; ")}. The table above remains the source of record.`
              : "No chart is drawn for this table: the selected columns are missing or contain only ranges and text. The table above remains the source of record.",
          ),
        );
        anchor.insertAdjacentElement("afterend", noteContainer);
        createdNodes.push(noteContainer);
        processedTables.current.add(tableElement);
        return;
      }

      const chartData = resolved.data;

      const renderTimeSeries = chartConfig.types.includes("time-series");
      const renderComparison = chartConfig.types.includes("comparison");

      // A series whose cells cannot be parsed (for example a "±18.58%"
      // uncertainty column) is reported instead of plotted as an empty bar set.
      const { data: plottable, dropped } = dropEmptyDatasets(chartData);

      // Create chart container
      const chartContainer = document.createElement("div");
      chartContainer.className =
        "chart-container my-8 bg-card border border-border rounded-lg p-6 shadow-sm";

      // Create title
      const title = document.createElement("h4");
      title.className = "text-lg font-semibold mb-4 text-foreground";
      title.textContent =
        chartConfig.title ??
        (renderTimeSeries && !renderComparison
          ? "Time Series Visualization"
          : renderComparison && !renderTimeSeries
            ? "Comparison Chart"
            : "Data Visualization");
      chartContainer.appendChild(title);

      // Insert the container before mounting charts so ResponsiveContainer can measure it.
      anchor.insertAdjacentElement("afterend", chartContainer);
      createdNodes.push(chartContainer);

      if (plottable.datasets.length === 0) {
        chartContainer.appendChild(
          createChartNote(
            "No numeric series available for this table, so no chart is drawn. The values above stay in the table.",
          ),
        );
      }

      // Render Charts
      if (renderTimeSeries && plottable.datasets.length > 0) {
        const section = createChartSection("Trend", "trend-chart");
        chartContainer.appendChild(section);
        const mount = section.querySelector(".chart-mount") as HTMLElement;
        mountChart(mount, <TimeSeriesChart data={plottable} height={300} />);
      }

      if (renderComparison && plottable.datasets.length > 0) {
        // One chart per unit: counts, S$ and percentages do not share an axis.
        const groups = splitDatasetsByUnit(plottable);
        groups.forEach((group) => {
          const label =
            groups.length === 1
              ? "Comparison"
              : `Comparison — ${CHART_UNIT_LABELS[group.unit]}`;
          const section = createChartSection(label, "comparison-chart");
          chartContainer.appendChild(section);
          const mount = section.querySelector(".chart-mount") as HTMLElement;
          mountChart(mount, <ComparisonChart data={group.data} height={300} />);
        });
      }

      if (dropped.length > 0) {
        chartContainer.appendChild(
          createChartNote(
            `Not charted: ${dropped.join(", ")} — the table cells do not contain a single numeric value (ranges, ± uncertainty or text). Read those columns in the table.`,
          ),
        );
      }

      processedTables.current.add(tableElement);
    });

    return () => {
      tornDown = true;
      for (const frame of frames) cancelAnimationFrame(frame);
      frames.length = 0;
      for (const root of roots) root.unmount();
      roots.length = 0;
      for (const node of createdNodes) node.remove();
      createdNodes.length = 0;
      // The containers are gone, so a re-run (StrictMode) must rebuild them.
      processedTables.current.clear();
    };
  }, []);

  return null;
}

function createChartNote(message: string): HTMLElement {
  const note = document.createElement("p");
  note.className = "text-sm text-muted-foreground";
  note.setAttribute("data-chart-note", "true");
  note.textContent = message;
  return note;
}

function createChartSection(title: string, className: string): HTMLElement {
  const section = document.createElement("div");
  section.className = "mb-6 last:mb-0";

  const heading = document.createElement("h5");
  heading.className = "text-sm font-medium mb-2 text-muted-foreground";
  heading.textContent = title;
  section.appendChild(heading);

  const mount = document.createElement("div");
  mount.className = `chart-mount ${className}`;
  section.appendChild(mount);

  return section;
}
