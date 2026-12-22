import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const AuthContext = createContext(null);

/** Holds who is signed in. user is undefined while checking, null when signed out, else the customer. Team members count as signed out here. */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined);

  useEffect(() => {
    let live = true;
    api.me().then((u) => live && setUser(u.role === "customer" ? u : null)).catch(() => live && setUser(null));
    return () => { live = false; };
  }, []);

  const signIn = useCallback(async (username, password) => {
    const u = await api.login(username, password);
    if (u.role !== "customer") {
      await api.logout().catch(() => {});
      throw new Error("This sign-in is for Lumo customers.");
    }
    setUser(u);
    return u;
  }, []);

  const signUp = useCallback(async (fields) => {
    const u = await api.signup(fields);
    setUser(u);
    return u;
  }, []);

  const signOut = useCallback(async () => {
    await api.logout().catch(() => {});
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, signIn, signUp, signOut }), [user, signIn, signUp, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** Returns the sign-in state and actions. */
export function useAuth() {
  return useContext(AuthContext);
}
