import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("工作台基础冒烟测试", () => {
  it("渲染中文平台顶栏与 ITU 国际标准基线", () => {
    render(<App />);
    expect(screen.getByText(/VDES & AIS 通信容量仿真工作台/i)).toBeInTheDocument();
    expect(screen.getByText(/ITU-R M\.2092-2/i)).toBeInTheDocument();
    expect(screen.getByText(/ITU-R M\.1371-6/i)).toBeInTheDocument();
    // 顶栏不再重复放置运行模式切换按钮，只保留主题切换
    expect(screen.getByRole("button", { name: /深色模式|浅色模式/i })).toBeInTheDocument();
  });
});
