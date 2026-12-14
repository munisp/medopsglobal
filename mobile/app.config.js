module.exports = ({ config }) => {
  const prod = ["production", "iq-production"].includes(
    process.env.EAS_BUILD_PROFILE,
  );
  if (
    process.env.EAS_BUILD_PROFILE?.startsWith("iq-") &&
    process.env.EXPO_PUBLIC_MEDOPS_PRODUCT !== "iq"
  )
    throw new Error("IQ profile requires the payer product");
  if (
    prod &&
    (!/^https:\/\/[\w.-]+(:\d+)?$/.test(
      process.env.EXPO_PUBLIC_MEDOPS_ORIGIN,
    ) ||
      !/^https:\/\/[\w.-]+(:\d+)?(\/[\w.-]+)*$/.test(
        process.env.EXPO_PUBLIC_MEDOPS_ISSUER,
      ) ||
      !process.env.EXPO_PUBLIC_MEDOPS_CLIENT_ID)
  )
    throw new Error("Configure production sign-in");
  if (process.env.EXPO_PUBLIC_MEDOPS_PRODUCT === "iq")
    return {
      ...config,
      name: "MedOps IQ",
      scheme: "medopsiq",
      slug: "medops-iq",
      ios: { ...config.ios, bundleIdentifier: "com.medopsglobal.iq" },
      android: { ...config.android, package: "com.medopsglobal.iq" },
    };
  if (
    prod &&
    process.env.EAS_BUILD_PLATFORM === "android" &&
    !process.env.GOOGLE_SERVICES_JSON
  )
    throw new Error("Set the Firebase application config file");
  return {
    ...config,
    plugins: [
      ...config.plugins,
      [
        "expo-notifications",
        {
          defaultChannel: "operations",
          mode: prod ? "production" : "development",
        },
      ],
    ],
    android: {
      ...config.android,
      ...(process.env.GOOGLE_SERVICES_JSON
        ? { googleServicesFile: process.env.GOOGLE_SERVICES_JSON }
        : {}),
    },
    ios: {
      ...config.ios,
      entitlements: { "aps-environment": prod ? "production" : "development" },
    },
  };
};
