/** 后端统一写 UTC ISO 时间；界面只展示浏览器本地时间，原始值放 title。 */
export function formatLocalTime(value: string, style: "short" | "long" = "short"): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  };
  if (style === "long") options.second = "2-digit";
  return date.toLocaleString("zh-CN", options);
}
