// Only the ECharts parts that static/js/sante-charts.js draws with: its chart types, its components and the SVG
// renderer it asks for (a third lighter than the full build, gzipped). Add the part here when a chart needs another.
import * as echarts from 'echarts/core';
import { BarChart, CustomChart, HeatmapChart, LineChart, PieChart, RadarChart, ScatterChart } from 'echarts/charts';
import {
  CalendarComponent, GraphicComponent, GridComponent, MarkAreaComponent, MarkLineComponent, PolarComponent,
  RadarComponent, TitleComponent, TooltipComponent, VisualMapPiecewiseComponent,
} from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';

echarts.use([
  BarChart, CustomChart, HeatmapChart, LineChart, PieChart, RadarChart, ScatterChart,
  CalendarComponent, GraphicComponent, GridComponent, MarkAreaComponent, MarkLineComponent, PolarComponent,
  RadarComponent, TitleComponent, TooltipComponent, VisualMapPiecewiseComponent,
  SVGRenderer,
]);
window.echarts = echarts;
