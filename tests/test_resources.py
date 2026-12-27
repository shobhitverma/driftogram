from driftogram import config, embed, pipeline, resources
from driftogram.resources import Machine


def test_tier_follows_free_memory_and_cores():
    assert resources.choose(Machine(cores=2, total_mb=16000, available_mb=9000)).name == "low"
    assert resources.choose(Machine(cores=8, total_mb=8000, available_mb=1200)).name == "low"
    assert resources.choose(Machine(cores=4, total_mb=8000, available_mb=3000)).name == "standard"
    assert resources.choose(Machine(cores=10, total_mb=16000, available_mb=4000)).name == "standard"
    assert resources.choose(Machine(cores=10, total_mb=32000, available_mb=12000)).name == "high"
    assert resources.choose(Machine(cores=4, total_mb=0, available_mb=0)).name == "standard"  # cannot tell


def test_tiers_scale_work_not_the_model():
    low, mid, high = (resources.tier_named(n, 8) for n in ("low", "standard", "high"))
    assert low.embed_batch < mid.embed_batch < high.embed_batch
    assert low.fit_sample < mid.fit_sample < high.fit_sample
    assert low.chunk < mid.chunk < high.chunk
    assert low.embed_threads == 4 and mid.embed_threads == 4 and high.embed_threads == 0
    assert resources.tier_named("low", 2).embed_threads == 1
    assert low.polite and not high.polite
    assert not hasattr(low, "embed_model")
    assert "8 cores" in mid.describe(Machine(8, 16000, 3072)) and "3.0 GB" in mid.describe(Machine(8, 16000, 3072))


def test_override_by_flag_or_environment(monkeypatch):
    monkeypatch.setattr(resources, "machine", lambda: Machine(16, 64000, 40000))
    assert resources.resolve(None)[0].name == "high"
    assert resources.resolve("low")[0].name == "low"
    monkeypatch.setenv("DRIFTOGRAM_TIER", "standard")
    assert resources.resolve(None)[0].name == "standard"
    assert resources.resolve("auto")[0].name == "standard"
    assert resources.resolve("high")[0].name == "high"  # the flag wins


def test_apply_sets_batch_threads_and_sample(monkeypatch):
    monkeypatch.setattr(resources.os, "nice", lambda n: None, raising=False)
    monkeypatch.setattr(pipeline, "LIMITS", config.LIMITS)
    monkeypatch.setattr(embed, "BATCH", 16)
    monkeypatch.setattr(embed, "THREADS", 0)
    resources.apply(resources.tier_named("low", 8))
    assert pipeline.LIMITS.fit_sample == 2000 and pipeline.LIMITS.chunk == 500
    assert embed.BATCH == 4 and embed.THREADS == 4


def test_worker_environment_limits_threads_without_overriding_the_user(monkeypatch):
    monkeypatch.delenv("NUMBA_NUM_THREADS", raising=False)
    monkeypatch.setenv("OMP_NUM_THREADS", "3")
    env = resources.worker_environment(resources.tier_named("low", 8))
    assert env["NUMBA_NUM_THREADS"] == "1" and env["OMP_NUM_THREADS"] == "3"
    assert "NUMBA_NUM_THREADS" not in resources.worker_environment(resources.tier_named("high", 8))
    assert "NUMBA_NUM_THREADS" not in resources.os.environ  # this process is left alone


def test_reading_free_memory_on_each_platform():
    linux = "MemTotal:       16000000 kB\nMemFree:          500000 kB\nMemAvailable:    4096000 kB\nCached: 1 kB\n"
    assert resources.parse_meminfo(linux) == 4000
    assert resources.parse_meminfo("MemFree: 1024000 kB\nBuffers: 1024 kB\nCached: 1023 kB\n") == 1001
    mac = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:      100000.\n"
           "Pages active:   900000.\nPages inactive:   50000.\nPages speculative: 10000.\nPages purgeable:  5000.\n")
    assert resources.parse_vm_stat(mac) == 165000 * 16384 // (1024 * 1024)
    here = resources.machine()
    assert here.cores >= 1 and here.total_mb > 0 and 0 < here.available_mb <= here.total_mb
