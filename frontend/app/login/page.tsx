"use client";
import {FormEvent,useState} from "react";
export default function LoginPage(){
 const [email,setEmail]=useState(""); const [password,setPassword]=useState(""); const [code,setCode]=useState("");
 const [challenge,setChallenge]=useState(""); const [error,setError]=useState(""); const [busy,setBusy]=useState(false);
 async function submit(e:FormEvent){
  e.preventDefault();setError("");setBusy(true);
  try{
   const base=process.env.NEXT_PUBLIC_API_URL||"http://localhost:8000";
   const endpoint=challenge?"/api/auth/mfa/verify-login":"/api/auth/login";
   const body=challenge?{challenge_token:challenge,code}:{email,password};
   const res=await fetch(base+endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
   const data=await res.json();
   if(!res.ok)throw new Error(data.detail||"Unable to sign in");
   if(data.mfa_required){setChallenge(data.challenge_token);setCode("");return;}
   localStorage.setItem("cp_token",data.access_token);localStorage.setItem("cp_user",JSON.stringify(data.user));window.location.href="/dashboard";
  }catch(err){setError(err instanceof Error?err.message:"Something went wrong");}
  finally{setBusy(false);}
 }
 return <main className="auth-wrap"><aside className="auth-aside"><div className="brand"><span className="brand-mark">C</span>CommercePilot</div><div><div className="eyebrow">WELCOME BACK</div><h1>Your commerce workspace is waiting.</h1><p>Sign in to manage your products, stores and daily operations from one connected place.</p></div><p>One Platform. Every Store. Smarter Business.</p></aside><section className="auth-main"><form className="auth-box" onSubmit={submit}><div className="eyebrow">SELLER WORKSPACE</div><h2>{challenge?"Two-factor verification":"Welcome back"}</h2><p>{challenge?"Enter the six-digit code from your authenticator app, or use a recovery code.":"Enter your account details to continue."}</p>{error&&<div className="form-error">{error}</div>}{!challenge?<><div className="field"><label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></div><div className="field"><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" required value={password} onChange={e=>setPassword(e.target.value)} placeholder="Your password"/></div></>:<div className="field"><label htmlFor="code">Authenticator or recovery code</label><input id="code" inputMode="text" autoComplete="one-time-code" required value={code} onChange={e=>setCode(e.target.value)} placeholder="6-digit code or recovery code"/></div>}<button className="btn" disabled={busy}>{busy?"Please wait…":challenge?"Verify and sign in":"Sign in to workspace"}</button>{challenge&&<div className="auth-switch"><button type="button" className="text-button" onClick={()=>{setChallenge("");setCode("");setError("");}}>Back to password</button></div>}<div className="auth-switch"><a href="/forgot-password">Forgot your password?</a></div><div className="auth-switch">New to CommercePilot? <a href="/signup">Create an account</a></div><div className="auth-switch"><a href="/">← Back to home</a></div></form></section></main>;
}
