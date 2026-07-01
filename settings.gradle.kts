pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        mavenCentral()
    }
}

rootProject.name = "swift-claim"

include(
    "services:claim-channel",
    "services:claim-core",
    "services:payment-consumer",
    "services:api-gateway",
)
