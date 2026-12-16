FROM mcr.microsoft.com/dotnet/sdk:10.0@sha256:8e275ae10c1e25bad09a33afd15ae38a96fb8c7b7183b3a158a35d58e4dd46da AS build
WORKDIR /src
COPY src/ConjuntoInteligente.CoreApi/ConjuntoInteligente.CoreApi.csproj src/ConjuntoInteligente.CoreApi/
COPY src/ConjuntoInteligente.CoreApi/packages.lock.json src/ConjuntoInteligente.CoreApi/
RUN dotnet restore src/ConjuntoInteligente.CoreApi/ConjuntoInteligente.CoreApi.csproj --locked-mode
COPY src/ src/
RUN dotnet publish src/ConjuntoInteligente.CoreApi/ConjuntoInteligente.CoreApi.csproj \
    --configuration Release --no-restore --output /app/publish

FROM mcr.microsoft.com/dotnet/aspnet:10.0@sha256:70aed2775011f119f2f2cca25a498b252db7bd67e6a683fd2b76ac729c21e784 AS runtime
WORKDIR /app
COPY --from=build /app/publish .
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080
USER app
ENTRYPOINT ["dotnet", "ConjuntoInteligente.CoreApi.dll"]
