import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, type ReactNode } from "react";

import { api, setCsrfToken, type Me } from "./api";

type AuthValue = {
  me: Me | undefined;
  loading: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      const me = await api.get<Me>("/auth/me");
      setCsrfToken(me.csrf_token);
      return me;
    },
    staleTime: 60_000,
  });

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ["me"] });
  }, [queryClient]);

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } finally {
      setCsrfToken(null);
      queryClient.clear();
      await queryClient.invalidateQueries({ queryKey: ["me"] });
    }
  }, [queryClient]);

  return (
    <AuthContext value={{ me: query.data, loading: query.isPending, refresh, logout }}>
      {children}
    </AuthContext>
  );
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}
