import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import sztuLogo from "../assets/sztu-logo.png";
import { Eye, EyeOff } from "lucide-react";
import { authApi } from "../api/auth";
import { useAuth } from "../store/auth";
import { ErrorNotice, useAction } from "../components/ui";
export default function LoginPage() {
  const [register, setRegister] = useState(false),
    [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [email, setEmail] = useState(""),
    [name, setName] = useState(""),
    [confirm, setConfirm] = useState(""),
    [showPassword, setShowPassword] = useState(false);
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
      <main className="login-card">
        <header className="login-brand">
          <span className="login-logo-frame"><img className="brand-logo-img" src={sztuLogo} alt="深圳技术大学" /></span>
          <h1>TuAgent</h1>
          <span className="lab-pill">SZTU · MSPIC LAB</span>
          <p>SINAMICS G120 智能诊断工作台</p>
        </header>
        <form className="login-form" aria-label={register ? "注册" : "登录"} onSubmit={submit}>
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
          <div className="password-field">
            <label htmlFor="password">密码</label>
            <div className="password-input">
            <input
              id="password"
              required
              type={showPassword ? "text" : "password"}
              autoComplete={register ? "new-password" : "current-password"}
              minLength={register ? 8 : 1}
              maxLength={256}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={register ? "至少 8 位密码" : "输入密码"}
            />
            <button type="button" aria-label={showPassword ? "隐藏密码" : "显示密码"}
              aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)}>
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
            </div>
          </div>
          {register && (
            <label>
              确认密码
              <input
                required
                type={showPassword ? "text" : "password"}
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
                setShowPassword(false);
                action.setError(undefined);
              }}
            >
              {register ? "返回登录" : "注册游客账号"}
            </button>
          </p>
        </form>
      </main>
    </div>
  );
}
