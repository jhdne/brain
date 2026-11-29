import { redirect } from "next/navigation";

export default function HomePage() {
  // Venom 前端是单文件 HTML(public/index.html,与 venom/index.html 相同)
  redirect("/index.html");
}
