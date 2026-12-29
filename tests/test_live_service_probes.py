from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import live_service_probes as PROBES


def deployment(namespace: str, name: str, replicas: int) -> dict:
    return {
        "kind": "Deployment",
        "metadata": {"namespace": namespace, "name": name},
        "spec": {"replicas": replicas},
    }


class RequiredServiceEndpointTests(unittest.TestCase):
    def check(self, replicas, extra=None):
        from cluster_inventory import WORKLOADS

        embeddings = next(w for w in WORKLOADS if w.name == "vllm-embeddings")
        services = [{"metadata": {"namespace": "vllm", "name": "embeddings-api"}, "spec": {}}]
        if extra:
            services.append({"metadata": {"namespace": "example", "name": extra}, "spec": {}})
        snapshot = {
            "services": services,
            "endpointslices.discovery.k8s.io": [],
            "Deployment": [deployment("vllm", embeddings.name, replicas)],
        }
        return PROBES.summarize(PROBES.endpoint_checks(snapshot, [embeddings]))

    def test_known_services_are_exempt_only_while_owner_declares_zero_replicas(self):
        self.assertIn("inactive", self.check(0))

    def test_zero_replica_exemption_stops_when_owner_is_activated(self):
        with self.assertRaisesRegex(PROBES.ProbeError, "vllm/embeddings-api"):
            self.check(1)

    def test_unmapped_empty_service_is_never_exempt(self):
        with self.assertRaisesRegex(PROBES.ProbeError, "example/unexpected"):
            self.check(0, "unexpected")


class AuthentikOutpostProbeTests(unittest.TestCase):
    def test_probe_uses_python_runtime_and_keeps_token_on_stdin(self) -> None:
        payload = {
            "results": [
                {
                    "name": "authentik Embedded Outpost",
                    "providers_obj": [
                        {"name": "Kubani FalkorDB Browser"},
                        {"name": "Kubani Qdrant"},
                    ],
                }
            ]
        }

        with (
            patch.object(
                PROBES,
                "get_secret_value",
                return_value="synthetic-bootstrap-token",
            ),
            patch.object(
                PROBES,
                "run_command",
                return_value=json.dumps(payload),
            ) as command,
        ):
            result = PROBES.probe_authentik_proxy_outpost_assignments()

        args = command.call_args.args[0]
        self.assertIn("python", args)
        self.assertFalse(any("curl" in argument for argument in args))
        self.assertFalse(any("synthetic-bootstrap-token" in argument for argument in args))
        self.assertEqual(
            command.call_args.kwargs["input_text"],
            "synthetic-bootstrap-token\n",
        )
        self.assertEqual(
            result,
            "Authentik embedded outpost has FalkorDB and Qdrant proxy providers",
        )


class OptionalModelProbeTests(unittest.TestCase):
    def test_embeddings_probe_skips_only_while_deployment_is_scaled_to_zero(self):
        snapshot = {"Deployment": [deployment("vllm", "vllm-embeddings", 0)]}
        with self.assertRaisesRegex(
            PROBES.ProbeSkip, "vllm/vllm-embeddings is intentionally inactive"
        ):
            PROBES.probe_embeddings_models(snapshot)

    def test_embeddings_probe_runs_when_deployment_is_active(self):
        snapshot = {"Deployment": [deployment("vllm", "vllm-embeddings", 1)]}
        with patch.object(PROBES, "probe_vllm_models", return_value="models") as model_probe:
            result = PROBES.probe_embeddings_models(snapshot)
        model_probe.assert_called_once_with("embeddings.almckay.io")
        self.assertEqual(result, "models")


if __name__ == "__main__":
    unittest.main()
