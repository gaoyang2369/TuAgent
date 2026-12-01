import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import {
  Activity,
  Cpu,
  Database,
  BookOpenCheck,
  ShieldCheck,
} from "lucide-react";
import { authApi } from "../api/auth";
import { useAuth } from "../store/auth";
import { ErrorNotice, useAction } from "../components/ui";
export default function LoginPage() {
  const [register, setRegister] = useState(false),
    [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [email, setEmail] = useState(""),
    [name, setName] = useState(""),
    [confirm, setConfirm] = useState("");
  const action = useAction(),
    authenticated = useAuth((s) => !!s.accessToken);
  if (authenticated) return <Navigate to="/workspace" replace />;
  function submit(e: FormEvent) {
    e.preventDefault();
    void action.run(async () => {
      if (register) {
        if (password !== confirm) throw new Error("两次输入的密码不一致");
        await authApi.register({
          username: username.trim(),
          password,
          email: email.trim(),
          display_name: name.trim() || username.trim(),
        });
      }
      useAuth
        .getState()
        .setTokens(await authApi.login(username.trim(), password));
    });
  }
  return (
    <div className="login-page">
      <section className="login-story">
        <div className="brand">
          <span className="brand-icon">
            <Cpu />
          </span>
          TuAgent
        </div>
        <div className="login-intro">
          <span className="eyebrow">SINAMICS G120 · 智能诊断平台</span>
          <h1>
            让每一次诊断，
            <br />
            都有据可循。
          </h1>
          <p>
            连接设备遥测与技术手册，
            <br />
            把复杂故障转化为可追溯的工程判断。
          </p>
          <div className="signal-art" aria-hidden="true">
            <Activity size={100} strokeWidth={0.8} />
            <div>
              <small>DIAGNOSTIC WORKBENCH</small>
              <strong>数据 · 证据 · 洞察</strong>
            </div>
          </div>
          <div className="login-features">
            <span>
              <Database size={17} />
              只读遥测分析
            </span>
            <span>
              <BookOpenCheck size={17} />
              原文证据溯源
            </span>
            <span>
              <ShieldCheck size={17} />
              独立工作空间
            </span>
          </div>
        </div>
        <small>为工业工程师打造的 AI 诊断工作台</small>
      </section>
      <section className="login-form-wrap">
        <form className="login-form" onSubmit={submit}>
          <span className="eyebrow">欢迎使用 TUAGENT</span>
          <h2>{register ? "创建工程师账号" : "登录诊断工作台"}</h2>
          <p className="muted">
            {register
              ? "建立你的专属诊断空间与手册知识库。"
              : "继续你的设备诊断与分析工作。"}
          </p>
          <ErrorNotice error={action.error} />
          <label>
            {register ? "用户名" : "用户名或邮箱"}
            <input
              autoComplete="username"
              required
              maxLength={register ? 64 : 128}
              pattern={register ? "[^@\\s]+" : undefined}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder={register ? "不含空格或 @" : "输入用户名或邮箱"}
            />
          </label>
          {register && (
            <>
              <label>
                邮箱
                <input
                  type="email"
                  required
                  maxLength={128}
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              <label>
                显示名称
                <input
                  maxLength={64}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="可选，默认使用用户名"
                />
              </label>
            </>
          )}
          <label>
            密码
            <input
              required
              type="password"
              autoComplete={register ? "new-password" : "current-password"}
              minLength={register ? 8 : 1}
              maxLength={256}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={register ? "至少 8 位密码" : "输入密码"}
            />
          </label>
          {register && (
            <label>
              确认密码
              <input
                required
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
              />
            </label>
          )}
          <button className="primary full" disabled={action.busy}>
            {action.busy
              ? "正在验证…"
              : register
                ? "注册并进入工作台"
                : "登录工作台"}
          </button>
          <p className="login-switch">
            {register ? "已有账号？" : "首次使用？"}
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setRegister(!register);
                action.setError(undefined);
              }}
            >
              {register ? "返回登录" : "注册工程师账号"}
            </button>
          </p>
        </form>
      </section>
    </div>
  );
}
