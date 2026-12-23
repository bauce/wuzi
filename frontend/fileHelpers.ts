import { ElMessage } from "element-plus";

export async function downloadFile(url: string, fallbackName: string) {
  try {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) {
      let msg = `导出失败 (${res.status})`;
      try {
        const j = await res.json();
        if (j?.detail) msg = j.detail;
      } catch {
        // ignore non-json error body
      }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const cd = res.headers.get("content-disposition") || "";
    let filename = fallbackName;
    const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match?.[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1]);
      } catch {
        filename = fallbackName;
      }
    }
    const a = document.createElement("a");
    const objUrl = URL.createObjectURL(blob);
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 3000);
    ElMessage.success(`已导出：${filename}`);
  } catch (e) {
    ElMessage.error((e as Error).message || "导出失败");
  }
}

export async function uploadSpreadsheet(url: string, file: File) {
  const sep = url.includes("?") ? "&" : "?";
  const target = `${url}${sep}filename=${encodeURIComponent(file.name)}`;
  const res = await fetch(target, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
  let body: any = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    throw new Error(body?.detail || `导入失败 (${res.status})`);
  }
  return body;
}

export function deptDiscountRate(dept: string): number {
  const d = String(dept || "");
  if (d.includes("办公")) return 0.9;
  if (d.includes("工程")) return 0.85;
  return 0.8;
}
